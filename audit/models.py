from django.conf import settings
from django.db import models

from core.tenancy import TenantManager


class AuditLog(models.Model):
    class Action(models.TextChoices):
        LOGIN = "login", "Signed in"
        LOGIN_FAILED = "login_failed", "Failed sign-in"
        LOGOUT = "logout", "Signed out"
        BUSINESS_REGISTERED = "business_registered", "Business registered"
        SETTINGS_CHANGED = "settings_changed", "Settings changed"
        STAFF_CREATED = "staff_created", "Staff added"
        STAFF_CHANGED = "staff_changed", "Staff changed"
        PASSWORD_RESET = "password_reset", "Password reset"
        PRODUCT_CREATED = "product_created", "Product added"
        PRODUCT_CHANGED = "product_changed", "Product changed"
        STOCK_RECEIVED = "stock_received", "Stock received"
        STOCK_ADJUSTED = "stock_adjusted", "Stock adjusted"
        SUPPLIER_CHANGED = "supplier_changed", "Supplier saved"
        PURCHASE_SAVED = "purchase_saved", "Purchase saved"
        PURCHASE_CANCELLED = "purchase_cancelled", "Purchase cancelled"
        SALE_COMPLETED = "sale_completed", "Sale completed"
        SALE_REFUSED = "sale_refused", "Sale refused"
        RETURN_PROCESSED = "return_processed", "Return processed"
        REPORT_EXPORTED = "report_exported", "Report exported"

    business = models.ForeignKey("accounts.Business", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    action = models.CharField(max_length=40, choices=Action.choices)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=60, blank=True)
    summary = models.CharField(max_length=300)
    data = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = TenantManager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["business", "-created_at"])]

    def __str__(self):
        return f"{self.get_action_display()}: {self.summary}"
