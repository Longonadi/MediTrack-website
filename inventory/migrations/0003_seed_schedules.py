from django.db import migrations

NOTE = "Placeholder default. Validate with a qualified Nigerian pharmacist before commercial use."

DEFAULTS = [
    dict(code="OTC", name="Over-the-counter", sort_order=10, requires_prescription=False, requires_pharmacist=False,
         allowed_for_pharmacy=True, allowed_for_ppmv=True,
         description="Medicines that may be sold without a prescription or pharmacist supervision."),
    dict(code="PHARM", name="Pharmacy medicine", sort_order=20, requires_prescription=False, requires_pharmacist=True,
         allowed_for_pharmacy=True, allowed_for_ppmv=False,
         description="No prescription needed, but sold under a registered pharmacist's supervision."),
    dict(code="POM", name="Prescription-only medicine", sort_order=30, requires_prescription=True, requires_pharmacist=True,
         allowed_for_pharmacy=True, allowed_for_ppmv=False,
         description="Sold only against a valid prescription, with a registered pharmacist overseeing the sale."),
    dict(code="CD", name="Controlled medicine", sort_order=40, requires_prescription=True, requires_pharmacist=True,
         allowed_for_pharmacy=True, allowed_for_ppmv=False,
         description="Prescription and pharmacist required. Additional controls may apply and need validation."),
]


def seed(apps, schema_editor):
    Schedule = apps.get_model("inventory", "ProductSchedule")
    for row in DEFAULTS:
        Schedule.objects.update_or_create(code=row["code"], defaults={**row, "validation_note": NOTE})


def unseed(apps, schema_editor):
    apps.get_model("inventory", "ProductSchedule").objects.filter(code__in=[r["code"] for r in DEFAULTS], products__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("inventory", "0002_initial")]
    operations = [migrations.RunPython(seed, unseed)]
