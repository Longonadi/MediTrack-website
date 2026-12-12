from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F
from django.utils import timezone


class Business(models.Model):
    class Type(models.TextChoices):
        PHARMACY = "pharmacy", "Licensed pharmacy"
        PPMV = "ppmv", "Patent and proprietary medicine vendor (PPMV)"

    name = models.CharField(max_length=160)
    business_type = models.CharField(max_length=20, choices=Type.choices)
    licence_number = models.CharField("Premises licence number", max_length=80, blank=True)
    superintendent_name = models.CharField("Superintendent pharmacist", max_length=160, blank=True)
    superintendent_reg_no = models.CharField("Superintendent registration number", max_length=80, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    currency_symbol = models.CharField(max_length=4, default="₦")
    expiry_alert_days = models.PositiveIntegerField(
        default=90, validators=[MinValueValidator(1), MaxValueValidator(730)],
        help_text="Batches expiring within this many days are flagged as expiring.")
    attendant_max_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Highest discount, as a percentage of the sale, a sales attendant may give.")
    pharmacist_max_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("10"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Highest discount, as a percentage of the sale, a pharmacist may give.")
    receipt_footer = models.CharField(max_length=200, blank=True)
    sale_sequence = models.PositiveIntegerField(default=0, editable=False)
    return_sequence = models.PositiveIntegerField(default=0, editable=False)
    purchase_sequence = models.PositiveIntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "businesses"

    def __str__(self):
        return self.name

    @property
    def is_ppmv(self):
        return self.business_type == self.Type.PPMV

    def next_number(self, field, prefix):
        """Atomically increment a per-business document counter and return e.g. 'S-000042'."""
        with transaction.atomic():
            Business.objects.filter(pk=self.pk).update(**{field: F(field) + 1})
            value = Business.objects.filter(pk=self.pk).values_list(field, flat=True).get()
        setattr(self, field, value)
        return f"{prefix}-{value:06d}"


class Branch(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="branches")
    name = models.CharField(max_length=120)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "branches"
        constraints = [models.UniqueConstraint(fields=["business", "name"], name="uniq_branch_name")]

    def __str__(self):
        return self.name


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self._create(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Administrator"
        PHARMACIST = "pharmacist", "Pharmacist"
        ATTENDANT = "attendant", "Sales attendant"

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=160)
    phone = models.CharField(max_length=40, blank=True)
    business = models.ForeignKey(Business, on_delete=models.CASCADE, null=True, blank=True, related_name="users")
    default_branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.ATTENDANT)
    is_registered_pharmacist = models.BooleanField(
        default=False, help_text="Holds a current pharmacist registration and may supervise prescription-only sales.")
    pharmacist_reg_no = models.CharField("Pharmacist registration number", max_length=80, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False, help_text="Platform operator access to the Django admin.")
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name or self.email

    def save(self, *args, **kwargs):
        self.email = (self.email or "").lower()
        if self.role == self.Role.PHARMACIST:
            self.is_registered_pharmacist = True
        super().save(*args, **kwargs)

    @property
    def can_supervise_rx(self):
        return bool(self.is_active and self.business_id and self.is_registered_pharmacist)

    def max_discount_percent(self):
        if self.role in (self.Role.OWNER, self.Role.ADMIN):
            return Decimal("100")
        if self.business is None:
            return Decimal("0")
        if self.role == self.Role.PHARMACIST:
            return self.business.pharmacist_max_discount
        return self.business.attendant_max_discount
