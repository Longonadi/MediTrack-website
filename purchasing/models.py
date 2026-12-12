from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from core.tenancy import TenantModel


class Supplier(TenantModel):
    name = models.CharField(max_length=160)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    registration_number = models.CharField(max_length=80, blank=True, help_text="Distributor or wholesaler licence number, if known.")
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["business", "name"], name="uniq_supplier_name")]

    def __str__(self):
        return self.name


class Purchase(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchases")
    branch = models.ForeignKey("accounts.Branch", on_delete=models.PROTECT, related_name="purchases")
    invoice_ref = models.CharField("Supplier invoice number", max_length=80, blank=True)
    ordered_on = models.DateField(default=timezone.localdate)
    received_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-ordered_on", "-id"]
        constraints = [models.UniqueConstraint(fields=["business", "number"], name="uniq_purchase_number")]

    def __str__(self):
        return self.number

    @property
    def total_cost(self):
        return sum((line.line_total for line in self.lines.all()), Decimal("0"))


class PurchaseLine(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="purchase_lines")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    batch_number = models.CharField(max_length=60)
    manufactured_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="purchase_line_qty_positive"),
            models.CheckConstraint(
                condition=Q(manufactured_on__isnull=True) | Q(expires_on__gt=F("manufactured_on")),
                name="purchase_line_expiry_after_manufacture"),
        ]

    @property
    def line_total(self):
        return (self.unit_cost or Decimal("0")) * (self.quantity or 0)
