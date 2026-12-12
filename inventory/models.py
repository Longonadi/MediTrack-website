from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from core.tenancy import TenantModel


class ProductSchedule(models.Model):
    """A configurable regulatory class. Platform-wide; edited by the platform operator in the admin.

    Defaults are placeholders that must be validated by a qualified Nigerian pharmacist
    (docs/REGULATORY_NOTES.md).
    """

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    requires_prescription = models.BooleanField(default=False)
    requires_pharmacist = models.BooleanField(default=False)
    allowed_for_pharmacy = models.BooleanField(default=True)
    allowed_for_ppmv = models.BooleanField(default=False)
    validation_note = models.CharField(max_length=300, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def allowed_for(self, business):
        if business.business_type == business.Type.PPMV:
            return self.allowed_for_ppmv
        return self.allowed_for_pharmacy

    @classmethod
    def available_to(cls, business):
        field = "allowed_for_ppmv" if business.is_ppmv else "allowed_for_pharmacy"
        return cls.objects.filter(**{field: True})


class Category(TenantModel):
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [models.UniqueConstraint(fields=["business", "name"], name="uniq_category_name")]

    def __str__(self):
        return self.name


class Product(TenantModel):
    class DosageForm(models.TextChoices):
        TABLET = "tablet", "Tablet"
        CAPSULE = "capsule", "Capsule"
        SYRUP = "syrup", "Syrup"
        SUSPENSION = "suspension", "Suspension"
        INJECTION = "injection", "Injection"
        INFUSION = "infusion", "Infusion"
        CREAM = "cream", "Cream"
        OINTMENT = "ointment", "Ointment"
        GEL = "gel", "Gel"
        DROPS = "drops", "Drops"
        INHALER = "inhaler", "Inhaler"
        SUPPOSITORY = "suppository", "Suppository"
        POWDER = "powder", "Powder"
        SACHET = "sachet", "Sachet"
        DEVICE = "device", "Device or consumable"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    brand_name = models.CharField(max_length=160)
    generic_name = models.CharField(max_length=160, blank=True)
    strength = models.CharField(max_length=60, blank=True, help_text="For example 500 mg or 250 mg/5 ml.")
    dosage_form = models.CharField(max_length=20, choices=DosageForm.choices, default=DosageForm.TABLET)
    unit = models.CharField(max_length=40, default="pack", help_text="The unit you sell and count in, for example pack, bottle or strip.")
    pack_size = models.CharField(max_length=60, blank=True, help_text="For example 2 × 10 tablets.")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    schedule = models.ForeignKey(ProductSchedule, on_delete=models.PROTECT, related_name="products")
    barcode = models.CharField(max_length=64, blank=True)
    purchase_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)])
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    reorder_level = models.PositiveIntegerField(default=0)
    preferred_supplier = models.ForeignKey("purchasing.Supplier", on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["brand_name", "strength"]
        constraints = [
            models.UniqueConstraint(fields=["business", "barcode"], condition=~Q(barcode=""), name="uniq_product_barcode"),
        ]
        indexes = [models.Index(fields=["business", "brand_name"]), models.Index(fields=["business", "generic_name"])]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        parts = [self.brand_name]
        if self.strength:
            parts.append(self.strength)
        parts.append(self.get_dosage_form_display().lower())
        return " ".join(parts)

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE


class Batch(TenantModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batches")
    branch = models.ForeignKey("accounts.Branch", on_delete=models.PROTECT, related_name="batches")
    supplier = models.ForeignKey("purchasing.Supplier", on_delete=models.SET_NULL, null=True, blank=True, related_name="batches")
    purchase_line = models.ForeignKey("purchasing.PurchaseLine", on_delete=models.SET_NULL, null=True, blank=True, related_name="batches")
    batch_number = models.CharField(max_length=60)
    manufactured_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField()
    quantity_received = models.PositiveIntegerField(default=0)
    quantity_on_hand = models.IntegerField(default=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)])
    received_on = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ["expires_on", "received_on", "id"]
        verbose_name_plural = "batches"
        constraints = [
            models.CheckConstraint(condition=Q(quantity_on_hand__gte=0), name="batch_qty_not_negative"),
            models.CheckConstraint(
                condition=Q(manufactured_on__isnull=True) | Q(expires_on__gt=F("manufactured_on")),
                name="batch_expiry_after_manufacture"),
            models.UniqueConstraint(fields=["product", "branch", "batch_number", "expires_on"], name="uniq_batch"),
        ]
        indexes = [models.Index(fields=["business", "expires_on"])]

    def __str__(self):
        return f"{self.batch_number} ({self.product})"

    def is_expired(self, today=None):
        return self.expires_on <= (today or timezone.localdate())

    def is_expiring(self, today=None):
        today = today or timezone.localdate()
        return not self.is_expired(today) and self.expires_on <= today + timedelta(days=self.business.expiry_alert_days)

    @property
    def expiry_state(self):
        today = timezone.localdate()
        if self.is_expired(today):
            return "expired"
        if self.is_expiring(today):
            return "expiring"
        return "ok"

    @property
    def stock_value(self):
        return self.unit_cost * self.quantity_on_hand

    @property
    def days_to_expiry(self):
        return (self.expires_on - timezone.localdate()).days


class StockMovement(TenantModel):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", "Received"
        SALE = "sale", "Sold"
        RETURN = "return", "Customer return"
        ADJUSTMENT = "adjustment", "Count adjustment"
        WRITE_OFF = "write_off", "Written off"

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="movements")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="movements")
    branch = models.ForeignKey("accounts.Branch", on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    quantity = models.IntegerField(help_text="Positive adds stock, negative removes it.")
    balance_after = models.IntegerField()
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["business", "-created_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.quantity:+d} {self.product}"
