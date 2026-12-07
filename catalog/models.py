from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.contrib.auth.models import User
from decimal import Decimal


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="Nombre")
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True, verbose_name="Descripción")
    icon = models.CharField(max_length=60, default="fa-tag", blank=True, verbose_name="Ícono FontAwesome")
    image_url = models.CharField(max_length=500, blank=True, default="", verbose_name="Imagen o Ícono de la Categoría")

    class Meta:
        verbose_name = "Categoría"
        verbose_name_plural = "Categorías"
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def get_image_url(self):
        """Devuelve la URL de la imagen del ícono de la categoría."""
        if self.image_url and self.image_url.strip():
            return self.image_url.strip()
        first_prod = self.products.first()
        if first_prod and first_prod.image_url:
            return first_prod.image_url
        return ""

    def get_icon(self):
        """Devuelve la clase CSS completa de FontAwesome para renderizar en la tienda."""
        if self.icon and self.icon.strip() and self.icon.strip() != "fa-tag":
            val = self.icon.strip()
            if val.startswith("fa-solid ") or val.startswith("fa-regular ") or val.startswith("fa-brands "):
                return val
            if val.startswith("fa-"):
                return f"fa-solid {val}"
            return f"fa-solid fa-{val}"
        
        # Deducción estética automática según el nombre
        name_lower = self.name.lower()
        if any(k in name_lower for k in ('telefon', 'celul', 'iphone', 'smart', 'movil')):
            return 'fa-solid fa-mobile-screen-button'
        elif any(k in name_lower for k in ('audifon', 'audio', 'auricular', 'parlante', 'corneta')):
            return 'fa-solid fa-headphones'
        elif any(k in name_lower for k in ('laptop', 'comput', 'pc', 'notebook', 'macbook')):
            return 'fa-solid fa-laptop'
        elif any(k in name_lower for k in ('tablet', 'ipad')):
            return 'fa-solid fa-tablet-screen-button'
        elif any(k in name_lower for k in ('reloj', 'watch', 'smartwatch')):
            return 'fa-solid fa-clock'
        elif any(k in name_lower for k in ('gaming', 'consola', 'play', 'xbox', 'nintendo')):
            return 'fa-solid fa-gamepad'
        elif any(k in name_lower for k in ('accesorio', 'cargador', 'cable', 'funda', 'adapter')):
            return 'fa-solid fa-plug'
        elif 'conjunto' in name_lower or 'set' in name_lower:
            return 'fa-solid fa-layer-group'
        return 'fa-solid fa-microchip'

    def __str__(self):
        return self.name


class Size(models.Model):
    name = models.CharField(max_length=20, unique=True, verbose_name="Talla")
    order = models.PositiveIntegerField(default=0, verbose_name="Orden de visualización")

    class Meta:
        verbose_name = "Talla"
        verbose_name_plural = "Tallas"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class Color(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name="Nombre del Color")
    hex_code = models.CharField(max_length=7, default="#000000", verbose_name="Código Hexadecimal")

    class Meta:
        verbose_name = "Color"
        verbose_name_plural = "Colores"
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.hex_code})"


class Product(models.Model):
    name = models.CharField(max_length=200, verbose_name="Nombre de la Prenda")
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="products", verbose_name="Categoría")
    sku = models.CharField(max_length=50, blank=True, verbose_name="Referencia / SKU")
    tvirtual_code = models.CharField(max_length=80, blank=True, default="", verbose_name="Código T-Virtual")
    currency = models.CharField(max_length=10, blank=True, default="USD", verbose_name="Moneda (T-Virtual)")
    description = models.TextField(blank=True, verbose_name="Descripción de la Prenda")
    image_url = models.URLField(max_length=500, verbose_name="URL de la Fotografía")
    
    # Precios y Reglas de Mayoreo
    price_retail = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Precio Detal (Unidad)")
    price_wholesale = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Precio al Mayor")
    wholesale_min_qty = models.PositiveIntegerField(default=6, verbose_name="Unidades Mínimas al Mayor")

    # Oferta / Descuento directo desde API T-Virtual (monto_oferta + rango de fechas)
    offer_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'), verbose_name="Descuento Oferta API (%)")
    offer_start_date = models.DateField(null=True, blank=True, verbose_name="Inicio Oferta API")
    offer_end_date = models.DateField(null=True, blank=True, verbose_name="Fin Oferta API")
    
    # Stock y Estado
    stock = models.PositiveIntegerField(default=50, verbose_name="Stock Disponible")
    is_active = models.BooleanField(default=True, verbose_name="Activo en Catálogo")
    is_featured = models.BooleanField(default=False, verbose_name="Destacado")
    is_immediate = models.BooleanField(default=True, verbose_name="⚡ Disponible ya (Entrega inmediata)")

    # Variantes
    sizes = models.ManyToManyField(Size, blank=True, related_name="products", verbose_name="Tallas Disponibles")
    colors = models.ManyToManyField(Color, blank=True, related_name="products", verbose_name="Colores Disponibles")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última Actualización")

    class Meta:
        verbose_name = "Prenda de Ropa"
        verbose_name_plural = "Prendas de Ropa"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name)
            slug = base_slug
            counter = 1
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def discount_percent(self):
        """Retorna el porcentaje de descuento vigente proveniente de la API (monto_oferta)."""
        if not self.offer_percent or self.offer_percent <= 0 or self.offer_percent >= 100:
            return 0
        today = timezone.localdate()
        if self.offer_start_date and today < self.offer_start_date:
            return 0
        if self.offer_end_date and today > self.offer_end_date:
            return 0
        return max(1, min(99, int(round(self.offer_percent))))

    @property
    def effective_retail_price(self):
        """Precio unitario al detal aplicando la oferta vigente de la API si existe."""
        if self.discount_percent > 0 and self.price_retail > 0:
            pct = Decimal(str(self.offer_percent))
            discounted = (self.price_retail * (Decimal('100') - pct) / Decimal('100')).quantize(Decimal('0.01'))
            if discounted > 0:
                return discounted
        return self.price_retail

    def get_images_list(self):
        """Retorna hasta un máximo de 4 fotografías de la prenda (WebP prioritarias)"""
        gallery = [img.image.url for img in self.gallery_images.all().order_by('order', 'id')[:4]]
        if gallery:
            return gallery
        if self.image_url:
            return [self.image_url]
        return ["https://images.unsplash.com/photo-1515886657613-9f3515b0c78f?w=800&auto=format&fit=crop&q=80"]

    @property
    def main_image(self):
        imgs = self.get_images_list()
        return imgs[0] if imgs else (self.image_url or "")

    def __str__(self):
        return f"{self.name} - Ref: {self.sku or 'N/A'}"


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="gallery_images", verbose_name="Prenda")
    image = models.ImageField(upload_to="products/webp/", verbose_name="Foto (WebP)")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="Orden (0 a 3)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Foto de Prenda"
        verbose_name_plural = "Fotos de Prenda (Máx 4 por publicación)"
        ordering = ['order', 'id']

    def __str__(self):
        return f"Foto #{self.order + 1} de {self.product.name}"


class StoreSetting(models.Model):
    store_name = models.CharField(max_length=150, default="LUMINA STUDIO", verbose_name="Nombre de la Tienda")
    store_subtitle = models.CharField(max_length=250, default="Catálogo Oficial · Ventas al Detal y al Mayor", verbose_name="Subtítulo")
    store_location = models.CharField(max_length=120, default="Caracas · Envíos Nacionales", verbose_name="Ubicación de la Tienda")
    store_address = models.CharField(max_length=255, default="Av. Principal, Local Comercial #101, Caracas", blank=True, verbose_name="Dirección Física del Negocio")
    owner_name = models.CharField(max_length=100, default="Equipo LUMINA", verbose_name="Nombre del Dueño")
    owner_phone = models.CharField(max_length=30, default="+584120000000", verbose_name="WhatsApp del Dueño (con código de país)")
    currency_symbol = models.CharField(max_length=5, default="$", verbose_name="Símbolo de Moneda")
    currency_code = models.CharField(max_length=5, default="USD", verbose_name="Código de Moneda")
    bcv_rate = models.DecimalField(max_digits=10, decimal_places=2, default=45.80, verbose_name="Tasa Bs. / USD (Referencial)")
    eur_rate = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="Tasa Bs. / EUR (Referencial)")
    use_custom_rate = models.BooleanField(default=False, verbose_name="Usar tasa personalizada (no sobrescribir con API)")
    announcement = models.CharField(max_length=300, default="✨ Precios de MAYOREO automáticos desde 6 piezas surtidas o por mínimo del modelo · Envíos MRW y Zoom", verbose_name="Anuncio Superior")
    
    # Mayoreo combinado
    combine_wholesale_enabled = models.BooleanField(default=True, verbose_name="Permitir combinar modelos surtidos para mayoreo")
    global_wholesale_min_units = models.PositiveIntegerField(default=6, verbose_name="Prendas surtidas en carrito para activar mayoreo global")

    # Banner Publicitario / Descuentos Destacados en la Página Principal
    promo_banner_active = models.BooleanField(default=True, verbose_name="Mostrar Banner Publicitario en Inicio")
    promo_badge = models.CharField(max_length=80, default="COLECCIÓN DESTACADA", blank=True, verbose_name="Etiqueta Superior")
    promo_title = models.CharField(max_length=200, default="Body Manga Larga Escote en V", blank=True, verbose_name="Título del Anuncio")
    promo_price = models.CharField(max_length=60, default="$19", blank=True, verbose_name="Precio o Descuento")
    promo_price_note = models.CharField(max_length=100, default="/ Tallas Disponibles", blank=True, verbose_name="Nota de Precio")
    promo_wholesale_note = models.CharField(max_length=200, default="Al Mayor: $13,00 (desde 5 uds)", blank=True, verbose_name="Texto de Descuento o Mayoreo")
    promo_button_text = models.CharField(max_length=60, default="Comprar Ahora", blank=True, verbose_name="Texto del Botón")
    promo_button_link = models.CharField(max_length=300, default="", blank=True, verbose_name="Enlace Personalizado (Opcional)")
    promo_image_url = models.CharField(max_length=500, default="", blank=True, verbose_name="Foto / Imagen del Banner")
    promo_product = models.ForeignKey('Product', on_delete=models.SET_NULL, null=True, blank=True, related_name="promo_banners", verbose_name="Prenda Vinculada")

    class Meta:
        verbose_name = "Configuración de la Tienda"
        verbose_name_plural = "Configuraciones de la Tienda"

    def __str__(self):
        return self.store_name

    @classmethod
    def get_settings(cls):
        settings_obj, _ = cls.objects.get_or_create(id=1)
        return settings_obj

    def sync_promo_from_product(self, product=None):
        """Mantiene sincronizado el precio promocional del banner si está vinculado a un producto."""
        target = product or self.promo_product
        if not target or self.promo_product_id != target.id:
            return False

        updated_fields = []
        sym = self.currency_symbol or '$'
        current_price = (self.promo_price or '').strip()
        if not current_price or current_price.startswith(('$', sym)):
            new_price = f"{sym}{target.effective_retail_price:.2f}"
            if self.promo_price != new_price:
                self.promo_price = new_price
                updated_fields.append('promo_price')

        current_wh = (self.promo_wholesale_note or '').strip()
        if current_wh.startswith('Al Mayor:'):
            new_wh = f"Al Mayor: {sym}{target.price_wholesale:.2f} (desde {target.wholesale_min_qty} uds)"
            if self.promo_wholesale_note != new_wh:
                self.promo_wholesale_note = new_wh
                updated_fields.append('promo_wholesale_note')

        if updated_fields:
            self.save(update_fields=updated_fields)
            return True
        return False


class Order(models.Model):
    STATUS_CHOICES = [
        ('Pendiente', 'Pendiente'),
        ('Confirmado', 'Confirmado'),
        ('Enviado', 'Enviado'),
        ('Entregado', 'Entregado'),
        ('Cancelado', 'Cancelado'),
    ]

    ORDER_TYPE_CHOICES = [
        ('retail', 'Venta al Detal'),
        ('wholesale', 'Pedido al Mayor'),
    ]

    order_number = models.CharField(max_length=30, unique=True, verbose_name="Número de Orden")
    customer_name = models.CharField(max_length=120, verbose_name="Nombre del Cliente")
    customer_dni = models.CharField(max_length=40, blank=True, default="", verbose_name="Cédula / RIF")
    customer_email = models.EmailField(max_length=150, blank=True, default="", verbose_name="Correo Electrónico")
    customer_phone = models.CharField(max_length=40, verbose_name="Teléfono / WhatsApp")
    customer_city = models.CharField(max_length=100, blank=True, verbose_name="Ciudad / Región")
    customer_address = models.TextField(blank=True, verbose_name="Dirección de Entrega")
    payment_method = models.CharField(max_length=80, default="Pago Móvil / Transferencia", verbose_name="Método de Pago")
    notes = models.TextField(blank=True, verbose_name="Notas del Pedido")
    
    order_type = models.CharField(max_length=20, choices=ORDER_TYPE_CHOICES, default='retail', verbose_name="Tipo de Tarifa")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='Pendiente', verbose_name="Estado")
    
    total_units = models.PositiveIntegerField(default=1, verbose_name="Unidades Totales")
    subtotal_retail = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name="Subtotal Detal")
    wholesale_savings = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name="Ahorro por Mayoreo")
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name="Total a Pagar")

    # Trazabilidad T-Virtual
    tvirtual_synced = models.BooleanField(default=False, verbose_name="Sincronizado con T-Virtual")
    tvirtual_quote_number = models.CharField(max_length=50, blank=True, default="", verbose_name="Nro. Cotización T-Virtual")
    tvirtual_invoice_number = models.CharField(max_length=50, blank=True, default="", verbose_name="Nro. Factura T-Virtual")
    tvirtual_sync_message = models.TextField(blank=True, default="", verbose_name="Mensaje Sincronización T-Virtual")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")

    class Meta:
        verbose_name = "Pedido"
        verbose_name_plural = "Pedidos"
        ordering = ['-created_at']

    def __str__(self):
        return f"#{self.order_number} - {self.customer_name} ({self.status})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items", verbose_name="Pedido")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items")
    product_name = models.CharField(max_length=200, verbose_name="Nombre de la Prenda")
    size_name = models.CharField(max_length=30, verbose_name="Talla")
    color_name = models.CharField(max_length=50, verbose_name="Color")
    color_hex = models.CharField(max_length=10, default="#000000", verbose_name="Color Hex")
    
    quantity = models.PositiveIntegerField(default=1, verbose_name="Cantidad")
    price_retail = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Precio Detal")
    price_applied = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Precio Unitario Aplicado")
    is_wholesale_applied = models.BooleanField(default=False, verbose_name="¿Aplicó Precio al Mayor?")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="Subtotal")

    class Meta:
        verbose_name = "Ítem de Pedido"
        verbose_name_plural = "Ítems de Pedido"

    def __str__(self):
        return f"{self.product_name} ({self.size_name}, {self.color_name}) x {self.quantity}"


class CustomerProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="customer_profile", verbose_name="Cuenta de Usuario")
    dni = models.CharField(max_length=30, blank=True, default="", verbose_name="Cédula / RIF")
    phone = models.CharField(max_length=40, blank=True, default="", verbose_name="Teléfono / WhatsApp")
    city = models.CharField(max_length=100, blank=True, default="", verbose_name="Ciudad / Estado")
    address = models.TextField(blank=True, default="", verbose_name="Dirección de Entrega")
    preferred_size = models.CharField(max_length=20, blank=True, default="Única", verbose_name="Talla Habitual")
    tvirtual_synced = models.BooleanField(default=False, verbose_name="Registrado en T-Virtual")

    class Meta:
        verbose_name = "Perfil de Cliente"
        verbose_name_plural = "Perfiles de Clientes"

    def __str__(self):
        return f"Perfil de {self.user.get_full_name() or self.user.username}"


class Review(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews", verbose_name="Prenda / Conjunto")
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="reviews", verbose_name="Usuario Registrado")
    author_name = models.CharField(max_length=100, verbose_name="Nombre del Usuario")
    rating = models.PositiveSmallIntegerField(default=5, verbose_name="Calificación (1-5)")
    size_purchased = models.CharField(max_length=20, blank=True, default="M", verbose_name="Talla Comprada")
    fit_feedback = models.CharField(max_length=40, blank=True, default="Fiel a la talla", verbose_name="Ajuste de la Prenda")
    comment = models.TextField(verbose_name="Comentario / Reseña")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha")

    class Meta:
        verbose_name = "Reseña de Prenda"
        verbose_name_plural = "Reseñas de Prendas"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.author_name} ({self.rating}★) - {self.product.name}"


class TVirtualConfig(models.Model):
    """Configuración de integración con el sistema ERP/POS T-Virtual."""
    is_enabled = models.BooleanField(default=False, verbose_name="Integración T-Virtual Activa")
    base_url = models.URLField(max_length=255, default="https://qa.tvirtual.net/api", verbose_name="URL Base API T-Virtual")
    bearer_token = models.TextField(blank=True, default="", verbose_name="Bearer Token")

    default_almacen = models.CharField(max_length=50, default="UNO", verbose_name="Almacén por Defecto")
    default_vendedor = models.CharField(max_length=50, default="ecommerce", verbose_name="Código de Vendedor")
    default_moneda = models.CharField(max_length=10, default="USD", verbose_name="Moneda por Defecto")
    default_tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00"),
        verbose_name="Tarifa IVA Decimal (ej: 0.16 o 0.00)"
    )
    default_bank_account = models.CharField(
        max_length=50, blank=True, default="",
        verbose_name="Cuenta Bancaria / Contable Asociada"
    )
    invoice_series = models.CharField(max_length=10, blank=True, default="", verbose_name="Serie de Facturación")

    auto_sync_orders = models.BooleanField(default=True, verbose_name="Enviar pedidos automáticamente como cotización")
    auto_sync_customers = models.BooleanField(default=True, verbose_name="Registrar/buscar clientes automáticamente por Cédula/RIF")
    auto_sync_inventory = models.BooleanField(default=True, verbose_name="Sincronizar inventario y tasa automáticamente")
    sync_interval_minutes = models.PositiveIntegerField(default=5, verbose_name="Intervalo de auto-sincronización (min)")

    last_sync_at = models.DateTimeField(null=True, blank=True, verbose_name="Última Sincronización")
    last_sync_status = models.CharField(max_length=255, blank=True, default="", verbose_name="Estado Última Sincronización")

    class Meta:
        verbose_name = "Configuración T-Virtual"
        verbose_name_plural = "Configuración T-Virtual"

    def __str__(self):
        estado = "Activa" if self.is_enabled else "Inactiva"
        return f"T-Virtual ({estado}) - {self.base_url}"

    @classmethod
    def get_config(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj



