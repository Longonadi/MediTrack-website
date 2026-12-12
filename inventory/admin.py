from django.contrib import admin

from .models import ProductSchedule


@admin.register(ProductSchedule)
class ProductScheduleAdmin(admin.ModelAdmin):
    """Platform operators configure regulatory schedules here. Changes affect every business."""
    list_display = ("code", "name", "requires_prescription", "requires_pharmacist", "allowed_for_pharmacy", "allowed_for_ppmv")
    list_editable = ("requires_prescription", "requires_pharmacist", "allowed_for_pharmacy", "allowed_for_ppmv")
