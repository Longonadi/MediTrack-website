"""Shared fixtures for tests."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import Branch, Business, User
from inventory import services as stock
from inventory.models import Product, ProductSchedule

PASSWORD = "test-pass-ledger-91"


def make_business(name="Test Pharmacy", kind=Business.Type.PHARMACY, **kw):
    b = Business.objects.create(name=name, business_type=kind, **kw)
    branch = Branch.objects.create(business=b, name="Main branch")
    return b, branch


def make_user(business, branch, role=User.Role.OWNER, email=None, pharmacist=None, **kw):
    email = email or f"{role}-{business.pk}@example.test"
    if pharmacist is None:
        pharmacist = role == User.Role.PHARMACIST
    return User.objects.create_user(email=email, password=PASSWORD, full_name=f"{role.title()} {business.pk}",
                                    business=business, default_branch=branch, role=role,
                                    is_registered_pharmacist=pharmacist, pharmacist_reg_no="REG-1" if pharmacist else "", **kw)


def schedule(code):
    return ProductSchedule.objects.get(code=code)


def make_product(business, name="Paracetamol", code="OTC", price="100", reorder=5, barcode=""):
    return Product.objects.create(business=business, brand_name=name, generic_name=name, strength="500 mg",
                                  dosage_form="tablet", unit="pack", schedule=schedule(code), selling_price=Decimal(price),
                                  purchase_price=Decimal("50"), reorder_level=reorder, barcode=barcode)


def add_batch(business, branch, product, lot, days, qty, cost="50", user=None):
    """Receive a batch expiring `days` from today. Negative days create an already-expired batch."""
    today = timezone.localdate()
    exp = today + timedelta(days=max(days, 1))
    batch = stock.receive(business=business, branch=branch, product=product, batch_number=lot, expires_on=exp,
                          quantity=qty, unit_cost=Decimal(cost), user=user)
    if days <= 0:
        batch.expires_on = today + timedelta(days=days)
        batch.save(update_fields=["expires_on"])
    return batch
