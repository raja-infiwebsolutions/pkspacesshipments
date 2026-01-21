from django.db import models
from django.utils import timezone
from datetime import date

class Country(models.Model):
    # ISO standard fields
    name = models.CharField(max_length=100)
    iso2_code = models.CharField(max_length=2, unique=True)     # US, IN, PA
    iso3_code = models.CharField(max_length=3, blank=True, null=True)     # USA, IND
    numeric_code = models.CharField(max_length=3, blank=True)

    # Shipment-related
    phone_code = models.CharField(max_length=10, blank=True)
    currency_code = models.CharField(max_length=3, blank=True)

    region = models.CharField(max_length=50, blank=True)
    subregion = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Party(models.Model):
    PARTY_TYPES = [
        ("buyer", "Buyer"),
        ("exporter", "Exporter"),
        ("manufacturer", "Manufacturer"),
        ("consignee", "Consignee"),
        ("notify", "Notify Party"),
    ]

    name = models.CharField(max_length=255)
    party_type = models.CharField(max_length=20, choices=PARTY_TYPES)

    address = models.TextField(blank=True)
    country = models.ForeignKey(Country, on_delete=models.SET_NULL, null=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)

    zoho_id = models.CharField(max_length=100, blank=True, null=True)  # if synced
    created_at = models.DateTimeField(auto_now_add=True)


class Product(models.Model):
    """All products from Zoho Books"""
    item_id = models.CharField(max_length=100, primary_key=True)
    name = models.CharField(max_length=255)
    sku = models.CharField(max_length=100, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    unit = models.CharField(max_length=50, blank=True, null=True)
    unit_price = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True)
    brand = models.CharField(max_length=255, blank=True, null=True)
    manufacturer = models.CharField(max_length=255, blank=True, null=True)
    category_name = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(max_length=50, blank=True, null=True)
    crm_owner_id = models.CharField(max_length=100, blank=True, null=True)
    tax_percentage = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    is_taxable = models.BooleanField(default=True)
    material = models.CharField(max_length=255, blank=True, null=True)
    color_finish = models.CharField(max_length=100, blank=True, null=True)
    dimensions = models.CharField(max_length=255, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    hs_code = models.CharField(max_length=50, blank=True, null=True)
    origin_country = models.ForeignKey(Country, related_name="origin_products", on_delete=models.SET_NULL, null=True)
    cost_price = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True)
    has_image = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.sku})"

class Project(models.Model):
    deal_number = models.CharField(max_length=100, unique=True)  # Must be unique and non-empty
    zoho_deal_id = models.CharField(max_length=100, unique=True, blank=True, null=True)  # Zoho CRM deal ID
    name = models.CharField(max_length=255)

    buyer = models.ForeignKey(Party, related_name="buyer_projects", on_delete=models.SET_NULL, null=True)
    exporter = models.ForeignKey(Party, related_name="exporter_projects", on_delete=models.SET_NULL, null=True)
    manufacturer = models.ForeignKey(Party, related_name="manufacturer_projects", on_delete=models.SET_NULL, null=True)

    origin_country = models.ForeignKey(Country, related_name="origin_projects", on_delete=models.SET_NULL, null=True)
    destination_country = models.ForeignKey(Country, related_name="destination_projects", on_delete=models.SET_NULL, null=True)

    industry = models.CharField(max_length=100, default='')
    export_purpose = models.CharField(max_length=100, default='')

    notify_party = models.ForeignKey(Party, related_name="notify_projects", on_delete=models.SET_NULL, null=True)
    consignee = models.ForeignKey(Party, related_name="consignee_projects", on_delete=models.SET_NULL, null=True)

    created_at = models.DateTimeField(default=timezone.now)


class SalesOrder(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE , null=True)

    order_number = models.CharField(max_length=100, unique=True)
    order_date = models.DateField()
    incoterm = models.CharField(max_length=20 , blank=True, null=True)
    zoho_id = models.CharField(max_length=100, blank=True, null=True)

class SalesOrderItem(models.Model):
    sales_order = models.ForeignKey(SalesOrder,on_delete=models.CASCADE,related_name="items")
    product = models.ForeignKey(Product,on_delete=models.PROTECT,related_name="sales_order_items")

    quantity = models.PositiveIntegerField()
    unit = models.CharField(max_length=50, blank=True, null=True)

    unit_price = models.DecimalField(max_digits=15,decimal_places=2)
    total_price = models.DecimalField(max_digits=18,decimal_places=2)
    zoho_line_item_id = models.CharField(max_length=100,blank=True,null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("sales_order", "product")

    def save(self, *args, **kwargs):
        self.total_price = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.sales_order.order_number} - {self.product.name}"


class PackingGroup(models.Model):
    """
    Logical packing definition for ONE SalesOrderItem
    Example: Sofa → packed into 3 boxes
    """
    sales_order_item = models.OneToOneField(
        SalesOrderItem,
        on_delete=models.CASCADE,
        related_name="packing_group"
    )

    total_boxes = models.PositiveIntegerField()

    # Cached totals (optional but VERY useful for invoices)
    total_net_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    total_gross_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    total_cbm = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Packing for {self.sales_order_item}"

class PackingBox(models.Model):
    """
    Physical box inside a PackingGroup
    Example: Box 1 of 3
    """
    packing_group = models.ForeignKey(
        PackingGroup,
        on_delete=models.CASCADE,
        related_name="boxes"
    )

    box_number = models.PositiveIntegerField()      # 1
    total_boxes = models.PositiveIntegerField()     # 3 (stored for display: "1 of 3")

    container_type = models.CharField(
        max_length=20,
        choices=[
            ("box", "Box"),
            ("crate", "Crate"),
            ("pallet", "Pallet"),
            ("bundle", "Bundle"),
        ],
        default="box"
    )

    # Dimensions
    length = models.DecimalField(max_digits=8, decimal_places=2)
    width = models.DecimalField(max_digits=8, decimal_places=2)
    height = models.DecimalField(max_digits=8, decimal_places=2)

    dimension_unit = models.CharField(
        max_length=10,
        choices=[("cm", "cm"), ("in", "in")],
        default="cm"
    )

    # Weights
    net_weight = models.DecimalField(max_digits=10, decimal_places=3)
    gross_weight = models.DecimalField(max_digits=10, decimal_places=3)

    weight_unit = models.CharField(
        max_length=10,
        choices=[("kg", "kg"), ("lb", "lb")],
        default="kg"
    )

    cbm = models.DecimalField(max_digits=10, decimal_places=3)

    wood_packaging = models.BooleanField(default=False)

    def __str__(self):
        return f"Box {self.box_number} of {self.total_boxes}"



class Invoice(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.SET_NULL, null=True)

    invoice_id = models.CharField(max_length=100, unique=True)
    invoice_number = models.CharField(max_length=50)
    reference_number = models.CharField(max_length=100, blank=True, null=True)

    booking_number = models.CharField(max_length=100, blank=True)
    shipping_bill_number = models.CharField(max_length=100, blank=True)

    container_type = models.CharField(max_length=50, default='', null=True)  
    seal_number = models.CharField(max_length=100, blank=True)

    export_date = models.DateField(default=date.today)

    origin_country = models.ForeignKey(Country, related_name="invoice_origin", on_delete=models.SET_NULL, null=True)
    destination_country = models.ForeignKey(Country, related_name="invoice_destination", on_delete=models.SET_NULL, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.invoice_number} - {self.sales_order.order_number}"

class PackingList(models.Model):
    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE)

    total_net_weight = models.DecimalField(max_digits=12, decimal_places=3)
    total_gross_weight = models.DecimalField(max_digits=12, decimal_places=3)
    total_cbm = models.DecimalField(max_digits=12, decimal_places=3)

    created_at = models.DateTimeField(auto_now_add=True)

class PackingItem(models.Model):
    packing_list = models.ForeignKey(PackingList, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)

    pieces = models.PositiveIntegerField()
    packages_count = models.PositiveIntegerField()

    hs_code = models.CharField(max_length=20)
    net_weight = models.DecimalField(max_digits=10, decimal_places=3)
    gross_weight = models.DecimalField(max_digits=10, decimal_places=3)
    cbm = models.DecimalField(max_digits=10, decimal_places=3)

class PackingContainer(models.Model):
    CONTAINER_TYPES = [
        ("box", "Box"),
        ("crate", "Crate"),
        ("pallet", "Pallet"),
        ("bundle", "Bundle"),
    ]

    packing_list = models.ForeignKey(PackingList, on_delete=models.CASCADE)

    box_number = models.AutoField(primary_key=True)
    container_type = models.CharField(max_length=20, choices=CONTAINER_TYPES)

    length_cm = models.DecimalField(max_digits=8, decimal_places=2)
    width_cm = models.DecimalField(max_digits=8, decimal_places=2)
    height_cm = models.DecimalField(max_digits=8, decimal_places=2)

    wood_packaging = models.BooleanField(default=False)

    net_weight = models.DecimalField(max_digits=10, decimal_places=3)
    cbm = models.DecimalField(max_digits=10, decimal_places=3)


class InvoiceItem(models.Model):
    invoice = models.ForeignKey(Invoice,on_delete=models.CASCADE,related_name="items")
    product = models.ForeignKey(Product,on_delete=models.PROTECT,related_name="invoice_items")

    sales_order_item = models.ForeignKey(SalesOrderItem,on_delete=models.SET_NULL,null=True,blank=True)

    quantity = models.PositiveIntegerField()
    unit = models.CharField(max_length=50, blank=True, null=True)

    unit_price = models.DecimalField(max_digits=15,decimal_places=2)
    total_price = models.DecimalField(max_digits=18,decimal_places=2)
    hs_code = models.CharField(max_length=50)
    origin_country = models.ForeignKey(Country,on_delete=models.SET_NULL,null=True)
    net_weight = models.DecimalField(max_digits=12, decimal_places=3)
    gross_weight = models.DecimalField(max_digits=12,decimal_places=3)
    cbm = models.DecimalField(max_digits=12,decimal_places=3)
    zoho_line_item_id = models.CharField( max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ("invoice", "product")


    def save(self, *args, **kwargs):
        self.total_price = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.invoice.invoice_number} - {self.product.name}"