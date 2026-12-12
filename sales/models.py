import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum

from core.tenancy import TenantModel


class Prescription(TenantModel):
    patient_name = models.CharField(max_length=160)
    prescriber_name = models.CharField(max_length=160)
    prescriber_reg_no = models.CharField("Prescriber registration number", max_length=80)
    facility = models.CharField("Hospital or clinic", max_length=160, blank=True)
    issued_on = models.DateField()
    notes = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.patient_name}, {self.prescriber_name} ({self.issued_on})"


class Sale(TenantModel):
    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        PARTLY_RETURNED = "partly_returned", "Partly returned"
        RETURNED = "returned", "Fully returned"

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    number = models.CharField(max_length=20)
    branch = models.ForeignKey("accounts.Branch", on_delete=models.PROTECT, related_name="sales")
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sales")
    supervising_pharmacist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="supervised_sales")
    prescription = models.ForeignKey(Prescription, on_delete=models.PROTECT, null=True, blank=True, related_name="sales")
    customer_name = models.CharField(max_length=160, blank=True)
    customer_phone = models.CharField(max_length=40, blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=12, decimal_places=2)
    cost_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2)
    change_given = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["business", "number"], name="uniq_sale_number"),
            models.CheckConstraint(condition=Q(total__gte=0), name="sale_total_not_negative"),
        ]
        indexes = [models.Index(fields=["business", "-created_at"])]

    def __str__(self):
        return self.number

    @property
    def refunded_total(self):
        return self.returns.aggregate(s=Sum("refund_amount"))["s"] or Decimal("0")

    @property
    def net_total(self):
        return self.total - self.refunded_total


class SaleLine(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="sale_lines")
    product_name = models.CharField(max_length=260, help_text="Name at the time of sale.")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), help_text="Share of the sale discount.")
    line_total = models.DecimalField(max_digits=12, decimal_places=2, help_text="After discount.")
    cost_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    requires_prescription = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]

    @property
    def returned_quantity(self):
        return self.return_lines.aggregate(s=Sum("quantity"))["s"] or 0

    @property
    def returnable_quantity(self):
        return self.quantity - self.returned_quantity

    @property
    def gross_total(self):
        return self.unit_price * self.quantity

    @property
    def net_unit_price(self):
        return (self.line_total / self.quantity).quantize(Decimal("0.01")) if self.quantity else Decimal("0")


class SaleAllocation(models.Model):
    """Which batch each unit of a sale line came from (FEFO)."""

    line = models.ForeignKey(SaleLine, on_delete=models.CASCADE, related_name="allocations")
    batch = models.ForeignKey("inventory.Batch", on_delete=models.PROTECT, related_name="allocations")
    quantity = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2)
    returned_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(returned_quantity__lte=models.F("quantity")), name="allocation_return_within_qty")]


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        TRANSFER = "transfer", "Bank transfer"
        CARD = "card", "Card (POS terminal)"
        OTHER = "other", "Other"

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=20, choices=Method.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    reference = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SaleReturn(TenantModel):
    number = models.CharField(max_length=20)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="returns")
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=300)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2)
    refund_method = models.CharField(max_length=20, choices=Payment.Method.choices)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["business", "number"], name="uniq_return_number")]

    def __str__(self):
        return self.number


class ReturnLine(models.Model):
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="lines")
    sale_line = models.ForeignKey(SaleLine, on_delete=models.PROTECT, related_name="return_lines")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    restocked_quantity = models.PositiveIntegerField(default=0)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    cost_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
