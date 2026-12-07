"""
Funciones de sincronización entre el catálogo/pedidos de Django y la API de T-Virtual.
"""

from datetime import date, datetime
from decimal import Decimal
import logging

from django.core.cache import cache
from django.utils import timezone

from catalog.models import Category, Product, StoreSetting, TVirtualConfig
from catalog.services.tvirtual import TVirtualAPIError, TVirtualClient, _parse_decimal

logger = logging.getLogger(__name__)


def _parse_offer_date(value):
    """Convierte fechas de oferta de T-Virtual (YYYY-MM-DD o DD/MM/YYYY) en objeto date."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()[:10]
    if not raw:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _extract_doc_number(resp, fallback):
    if isinstance(resp, dict):
        for key in ('numero', 'numero_documento', 'nro_documento', 'documento', 'factura', 'id'):
            val = resp.get(key)
            if val:
                return str(val)
        data = resp.get('data')
        if isinstance(data, dict):
            for key in ('numero', 'numero_documento', 'nro_documento', 'documento', 'factura', 'id'):
                val = data.get(key)
                if val:
                    return str(val)
    return str(fallback)


def _ensure_order_customer(config, client, order):
    """Intenta sincronizar/crear el cliente en T-Virtual y retorna el error si falló."""
    if not (config.auto_sync_customers and order.customer_dni):
        return None
    customer_email = (getattr(order, 'customer_email', '') or '').strip()
    if not customer_email:
        from catalog.models import CustomerProfile
        clean_dni = order.customer_dni.strip().upper().replace('-', '')
        prof = CustomerProfile.objects.select_related('user').filter(
            dni__iexact=order.customer_dni.strip()
        ).first() or CustomerProfile.objects.select_related('user').filter(
            dni__iexact=clean_dni
        ).first()
        if prof and prof.user and prof.user.email:
            customer_email = prof.user.email
    try:
        client.ensure_customer(
            cedrif=order.customer_dni,
            nombre=order.customer_name,
            telefono=order.customer_phone,
            email=customer_email,
            direccion=order.customer_address or order.customer_city,
        )
        return None
    except TVirtualAPIError as cust_err:
        logger.warning("No se pudo sincronizar cliente %s en T-Virtual: %s", order.customer_dni, cust_err)
        return cust_err.message


def sync_order_quote(order, client=None):
    """Sincroniza una orden como cotización en T-Virtual y actualiza su estado local."""
    config = TVirtualConfig.get_config()
    client = client or TVirtualClient(config)
    settings = StoreSetting.get_settings()
    bcv_rate = settings.bcv_rate or Decimal('1.00')
    customer_sync_error = None

    try:
        customer_sync_error = _ensure_order_customer(config, client, order)

        resp = client.create_quote_order(order, bcv_rate=bcv_rate)
        quote_num = _extract_doc_number(resp, order.order_number)

        order.tvirtual_synced = True
        order.tvirtual_quote_number = quote_num
        order.tvirtual_sync_message = f"Cotización #{quote_num} registrada en T-Virtual"
        order.save(update_fields=['tvirtual_synced', 'tvirtual_quote_number', 'tvirtual_sync_message'])
        return True, order.tvirtual_sync_message, resp

    except TVirtualAPIError as exc:
        err_msg = exc.message
        if customer_sync_error:
            err_msg = f"{err_msg} (Registro automático de cliente falló: {customer_sync_error})"
        order.tvirtual_synced = False
        order.tvirtual_sync_message = f"Error T-Virtual: {err_msg}"
        order.save(update_fields=['tvirtual_synced', 'tvirtual_sync_message'])
        return False, err_msg, exc.payload


def emit_order_invoice(order, client=None):
    """Emite la factura digital de un pedido en T-Virtual."""
    config = TVirtualConfig.get_config()
    client = client or TVirtualClient(config)
    settings = StoreSetting.get_settings()
    bcv_rate = settings.bcv_rate or Decimal('1.00')
    customer_sync_error = None

    try:
        customer_sync_error = _ensure_order_customer(config, client, order)

        resp = client.create_digital_invoice(order, bcv_rate=bcv_rate)
        inv_num = _extract_doc_number(resp, f"FAC-{order.order_number}")

        order.tvirtual_synced = True
        order.tvirtual_invoice_number = inv_num
        order.tvirtual_sync_message = f"Factura digital #{inv_num} emitida en T-Virtual"
        order.save(update_fields=['tvirtual_synced', 'tvirtual_invoice_number', 'tvirtual_sync_message'])
        return True, order.tvirtual_sync_message, resp

    except TVirtualAPIError as exc:
        err_msg = exc.message
        if customer_sync_error:
            err_msg = f"{err_msg} (Registro automático de cliente falló: {customer_sync_error})"
        order.tvirtual_sync_message = f"Error facturando en T-Virtual: {err_msg}"
        order.save(update_fields=['tvirtual_sync_message'])
        return False, err_msg, exc.payload


def _normalize_currency_code(raw_code):
    """Normaliza códigos o nombres de moneda a ISO (USD, VES, EUR)."""
    val = (raw_code or '').strip().upper()
    if not val:
        return ''
    if val in ('VES', 'BS', 'BS.', 'BOLIVAR', 'BOLIVARES', 'BOLÍVAR', 'BOLÍVARES'):
        return 'VES'
    if val in ('USD', '$', 'DOLAR', 'DOLARES', 'DÓLAR', 'DÓLARES'):
        return 'USD'
    if val in ('EUR', '€', 'EURO', 'EUROS'):
        return 'EUR'
    return val[:10]


def _convert_currency_amount(amount, from_currency, to_currency, usd_rate, eur_rate):
    """Convierte un monto desde la moneda del producto en T-Virtual hacia la moneda de la tienda."""
    if not amount or amount <= 0:
        return amount
    src = _normalize_currency_code(from_currency)
    dst = _normalize_currency_code(to_currency)
    if not src or not dst or src == dst:
        return amount

    if src == 'VES':
        in_ves = amount
    elif src == 'USD' and usd_rate and usd_rate > 0:
        in_ves = amount * usd_rate
    elif src == 'EUR' and eur_rate and eur_rate > 0:
        in_ves = amount * eur_rate
    else:
        return amount

    if dst == 'VES':
        return in_ves.quantize(Decimal('0.01'))
    if dst == 'USD' and usd_rate and usd_rate > 0:
        return (in_ves / usd_rate).quantize(Decimal('0.01'))
    if dst == 'EUR' and eur_rate and eur_rate > 0:
        return (in_ves / eur_rate).quantize(Decimal('0.01'))
    return amount


def sync_catalog_from_tvirtual(client=None, limit=100):
    """Importa categorías y productos activos desde T-Virtual al catálogo local."""
    config = TVirtualConfig.get_config()
    client = client or TVirtualClient(config)
    tcomm_cfg = sync_tcomm_config(client=client)
    settings_obj = StoreSetting.get_settings()
    store_currency = _normalize_currency_code(
        settings_obj.currency_code or config.default_moneda or 'USD'
    ) or 'USD'
    usd_rate = settings_obj.bcv_rate or Decimal('0.00')
    eur_rate = settings_obj.eur_rate or Decimal('0.00')
    active_price_key = (tcomm_cfg.get('precio') or 'precio1').strip().lower()
    if active_price_key not in ('precio1', 'precio2', 'precio3', 'precio4'):
        active_price_key = 'precio1'

    categories_created = 0
    products_created = 0
    products_updated = 0
    synced_codes = set()

    remote_cats = client.list_categories()
    default_cat, _ = Category.objects.get_or_create(name='General')

    for rc in remote_cats:
        if isinstance(rc, str):
            cat_name = rc.strip()
        elif isinstance(rc, dict):
            cat_name = (rc.get('nombre') or rc.get('categoria') or rc.get('descripcion') or '').strip()
        else:
            cat_name = ''
        if cat_name:
            _, created = Category.objects.get_or_create(name=cat_name[:100])
            if created:
                categories_created += 1

    remote_prods = client.search_products(estatus='Activo', limit=limit, offset=0)
    for rp in remote_prods:
        if not isinstance(rp, dict):
            continue
        code = str(rp.get('codigo') or rp.get('sku') or '').strip()
        name = str(rp.get('articulo') or rp.get('nombre') or rp.get('descripcion') or '').strip()
        if not name:
            continue
        if code:
            synced_codes.add(code)

        cat_name = str(rp.get('categoria') or rp.get('nombre_categoria') or '').strip()
        if cat_name:
            cat_obj, cat_created = Category.objects.get_or_create(name=cat_name[:100])
            if cat_created:
                categories_created += 1
        else:
            cat_obj = default_cat

        raw_active_price = (
            rp.get(active_price_key)
            or rp.get('precio')
            or rp.get('precio1')
            or rp.get('precio_detal')
            or rp.get('precio_venta')
        )
        price_retail = _parse_decimal(
            raw_active_price,
            default=Decimal('10.00'),
        )
        wholesale_min = int(_parse_decimal(rp.get('cantidad_mayor'), default=Decimal('6')) or 6)
        wholesale_min = max(1, wholesale_min)

        raw_wholesale = _parse_decimal(
            rp.get('precio_mayor') or rp.get('precio2') or rp.get('precio_mayoreo'),
            default=price_retail,
        )
        if wholesale_min > 1 and raw_wholesale > price_retail and price_retail > 0:
            # En T-Virtual la columna Mayor suele expresar el total del lote (cantidad_mayor unidades).
            price_wholesale = (raw_wholesale / Decimal(wholesale_min)).quantize(Decimal('0.01'))
        else:
            price_wholesale = raw_wholesale

        if price_wholesale <= 0 or (price_retail > 0 and price_wholesale < (price_retail * Decimal('0.05'))):
            price_wholesale = price_retail

        raw_stock = rp.get('existencia') if 'existencia' in rp else (rp.get('stock') or rp.get('cantidad') or 0)
        if isinstance(raw_stock, list):
            stock_val = sum(
                int(_parse_decimal(s.get('existencia') or s.get('cantidad') or 0, default=Decimal('0')))
                for s in raw_stock if isinstance(s, dict)
            )
        else:
            stock_val = int(_parse_decimal(raw_stock, default=Decimal('0')))
        stock_val = max(0, stock_val)

        imgs = rp.get('imagenes')
        image_url = ''
        if isinstance(imgs, list) and imgs:
            first_img = imgs[0]
            if isinstance(first_img, dict):
                image_url = str(first_img.get('url_imagen') or first_img.get('url') or '').strip()
            elif isinstance(first_img, str):
                image_url = first_img.strip()
        if not image_url:
            image_url = str(rp.get('imagen') or '').strip()

        desc = str(rp.get('descripcion_larga') or rp.get('descripcioncorta') or rp.get('observacion') or '').strip()
        raw_prod_currency = _normalize_currency_code(rp.get('moneda') or rp.get('currency') or '') or store_currency
        if raw_prod_currency != store_currency:
            price_retail = _convert_currency_amount(price_retail, raw_prod_currency, store_currency, usd_rate, eur_rate)
            price_wholesale = _convert_currency_amount(price_wholesale, raw_prod_currency, store_currency, usd_rate, eur_rate)
        currency = store_currency[:10]
        raw_pct = _parse_decimal(
            rp.get('porcentaje_descuento') or rp.get('p_descuento') or rp.get('porcentaje_oferta') or 0,
            default=Decimal('0.00'),
        )
        raw_offer_price = _parse_decimal(rp.get('monto_oferta') or 0, default=Decimal('0.00'))
        offer_price = raw_offer_price
        if raw_prod_currency != store_currency and offer_price > 0:
            converted_offer = _convert_currency_amount(offer_price, raw_prod_currency, store_currency, usd_rate, eur_rate)
            # En T-Virtual, cuando moneda='VES', precio1 viene en Bs. pero monto_oferta suele venir en USD.
            # Si al convertir monto_oferta de VES a USD cae por debajo del 5% del precio detal, ya estaba en USD.
            if (
                raw_prod_currency == 'VES'
                and price_retail > 0
                and converted_offer < (price_retail * Decimal('0.05'))
            ):
                offer_price = raw_offer_price
            else:
                offer_price = converted_offer
        if raw_pct > 0:
            offer_percent = max(Decimal('0.00'), min(Decimal('100.00'), raw_pct))
        elif price_retail > 0 and Decimal('0.00') < offer_price < price_retail:
            offer_percent = (((price_retail - offer_price) / price_retail) * Decimal('100')).quantize(Decimal('0.01'))
        else:
            offer_percent = Decimal('0.00')
        offer_start = _parse_offer_date(rp.get('fecha_oferta_i'))
        offer_end = _parse_offer_date(rp.get('fecha_oferta_f'))

        product = None
        if code:
            product = Product.objects.filter(tvirtual_code=code).first() or Product.objects.filter(sku=code).first()

        if product:
            product.name = name[:200]
            product.category = cat_obj
            product.tvirtual_code = code
            if not product.sku and code:
                product.sku = code[:50]
            if currency:
                product.currency = currency
            if price_retail > 0:
                product.price_retail = price_retail
            if price_wholesale > 0:
                product.price_wholesale = price_wholesale
            product.offer_percent = offer_percent
            product.offer_start_date = offer_start
            product.offer_end_date = offer_end
            product.wholesale_min_qty = wholesale_min
            product.stock = stock_val
            if image_url:
                product.image_url = image_url[:500]
            elif 'imagenes' in rp or 'imagen' in rp:
                product.image_url = 'https://images.unsplash.com/photo-1515886657613-9f3515b0c78f?w=800&auto=format&fit=crop&q=80'
            if desc and not product.description:
                product.description = desc
            product.is_active = True
            product.save()
            products_updated += 1
        else:
            Product.objects.create(
                name=name[:200],
                category=cat_obj,
                sku=code[:50],
                tvirtual_code=code[:80],
                currency=currency or (config.default_moneda or 'USD')[:10],
                description=desc,
                image_url=(image_url or 'https://images.unsplash.com/photo-1515886657613-9f3515b0c78f?w=800&auto=format&fit=crop&q=80')[:500],
                price_retail=price_retail if price_retail > 0 else Decimal('1.00'),
                price_wholesale=price_wholesale if price_wholesale > 0 else Decimal('1.00'),
                offer_percent=offer_percent,
                offer_start_date=offer_start,
                offer_end_date=offer_end,
                wholesale_min_qty=wholesale_min,
                stock=stock_val,
                is_active=True,
            )
            products_created += 1

    if synced_codes:
        Product.objects.filter(is_active=True).exclude(tvirtual_code='').exclude(
            tvirtual_code__in=synced_codes
        ).update(is_active=False)

    settings_obj = StoreSetting.get_settings()
    if settings_obj.promo_product_id:
        settings_obj.sync_promo_from_product()

    config.last_sync_at = timezone.now()
    config.last_sync_status = (
        f"OK: {categories_created} cat. nuevas, {products_created} prod. nuevos, {products_updated} actualizados"
    )
    config.save(update_fields=['last_sync_at', 'last_sync_status'])

    return {
        'categories_created': categories_created,
        'products_created': products_created,
        'products_updated': products_updated,
        'total_remote_products': len(remote_prods),
    }


TCOMM_CONFIG_CACHE_KEY = 'tcomm_config_data'


def _is_tvirtual_ready(config=None):
    """Indica si la integración T-Virtual está activa y cuenta con Bearer Token."""
    from django.conf import settings as django_settings

    config = config or TVirtualConfig.get_config()
    has_token = bool(
        (config.bearer_token or '').strip()
        or getattr(django_settings, 'TVIRTUAL_BEARER_TOKEN', '').strip()
    )
    return bool(config.is_enabled and has_token), config


def _apply_tcomm_config_to_store(datos, config):
    """Actualiza StoreSetting y TVirtualConfig con los datos recibidos de GET /tcomm/config."""
    if not isinstance(datos, dict) or not datos:
        return

    settings_obj = StoreSetting.get_settings()
    updated_fields = []

    field_map = (
        ('nombre', 'store_name', 150),
        ('descripcion', 'store_subtitle', 250),
        ('direccion', 'store_address', 255),
    )
    for api_key, model_field, max_len in field_map:
        val = (datos.get(api_key) or '').strip()
        if val and getattr(settings_obj, model_field) != val[:max_len]:
            setattr(settings_obj, model_field, val[:max_len])
            updated_fields.append(model_field)

    phone_val = (datos.get('whatsapp') or datos.get('telefonos') or '').strip()
    if phone_val and settings_obj.owner_phone != phone_val[:30]:
        settings_obj.owner_phone = phone_val[:30]
        updated_fields.append('owner_phone')

    codigo_iso = (datos.get('codigo_iso') or '').strip().upper()
    abreviatura = (datos.get('abreviatura') or '').strip()
    if codigo_iso and settings_obj.currency_code != codigo_iso[:5]:
        settings_obj.currency_code = codigo_iso[:5]
        updated_fields.append('currency_code')

    symbol = '$' if codigo_iso == 'USD' else (abreviatura[:5] if abreviatura else '')
    if symbol and settings_obj.currency_symbol != symbol:
        settings_obj.currency_symbol = symbol
        updated_fields.append('currency_symbol')

    if updated_fields:
        settings_obj.save(update_fields=updated_fields)

    if codigo_iso and config.default_moneda != codigo_iso[:10]:
        config.default_moneda = codigo_iso[:10]
        config.save(update_fields=['default_moneda'])


def sync_tcomm_config(client=None, force=False):
    """
    Carga la configuración de la tienda virtual desde GET /tcomm/config,
    la cachea y sincroniza StoreSetting.
    """
    ready, config = _is_tvirtual_ready()
    if not ready:
        return {}

    if not force:
        cached = cache.get(TCOMM_CONFIG_CACHE_KEY)
        if cached is not None:
            return cached

    client = client or TVirtualClient(config)
    ttl = max(60, (config.sync_interval_minutes or 5) * 60)
    try:
        datos = client.get_tcomm_config()
        if isinstance(datos, dict) and datos:
            _apply_tcomm_config_to_store(datos, config)
            cache.set(TCOMM_CONFIG_CACHE_KEY, datos, ttl)
            return datos
        cache.set(TCOMM_CONFIG_CACHE_KEY, {}, 60)
        return {}
    except TVirtualAPIError as exc:
        logger.warning("No se pudo obtener configuración T-Commerce (/tcomm/config): %s", exc.message)
        cache.set(TCOMM_CONFIG_CACHE_KEY, {}, 60)
        return {}


def auto_sync_if_due(force=False):
    """
    Sincroniza automáticamente inventario, categorías y tasa cambiaria desde T-Virtual
    si la integración está activa y ha pasado el intervalo configurado.
    """
    ready, config = _is_tvirtual_ready()
    if not ready:
        return False

    if not force:
        if not config.auto_sync_inventory:
            return False
        interval_min = config.sync_interval_minutes if config.sync_interval_minutes is not None else 0
        if interval_min > 0 and config.last_sync_at:
            elapsed = (timezone.now() - config.last_sync_at).total_seconds()
            if elapsed < interval_min * 60:
                return False

    client = TVirtualClient(config)
    try:
        sync_tcomm_config(client=client, force=True)
        sync_catalog_from_tvirtual(client=client)
        try:
            settings_obj = StoreSetting.get_settings()
            if not settings_obj.use_custom_rate:
                rate, _ = client.get_exchange_rate()
                if rate and rate > 0:
                    settings_obj.bcv_rate = rate
                    settings_obj.save(update_fields=['bcv_rate'])
        except TVirtualAPIError:
            pass
        return True
    except TVirtualAPIError as exc:
        logger.warning("Auto-sincronización T-Virtual fallida: %s", exc.message)
        config.last_sync_at = timezone.now()
        config.last_sync_status = f"Error auto-sync: {exc.message[:220]}"
        config.save(update_fields=['last_sync_at', 'last_sync_status'])
        return False


def sync_customer_profile(profile, client=None, clave=''):
    """Registra o valida un cliente del ecommerce en T-Virtual (/prov-clientes/buscar y /cargar)."""
    ready, config = _is_tvirtual_ready()
    if not ready or not profile.dni:
        return False, 'Sin sincronización requerida'

    client = client or TVirtualClient(config)
    try:
        client.ensure_customer(
            cedrif=profile.dni,
            nombre=profile.user.first_name or profile.user.username,
            telefono=profile.phone,
            email=profile.user.email,
            direccion=profile.address or profile.city or 'Sin dirección especificada',
            user_tcomm=profile.user.email,
            clave=clave,
        )
        profile.tvirtual_synced = True
        profile.save(update_fields=['tvirtual_synced'])
        return True, 'Cliente sincronizado en T-Virtual'
    except TVirtualAPIError as exc:
        logger.warning("No se pudo registrar cliente %s en T-Virtual: %s", profile.dni, exc.message)
        return False, exc.message
