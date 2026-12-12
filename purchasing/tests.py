from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.testing import make_business, make_product, make_user
from inventory.models import Batch, StockMovement
from purchasing.models import Purchase, Supplier


class PurchaseTests(TestCase):
    def setUp(self):
        self.b, self.br = make_business()
        self.user = make_user(self.b, self.br, User.Role.PHARMACIST)
        self.supplier = Supplier.objects.create(business=self.b, name="Delta Pharma")
        self.p = make_product(self.b)
        self.client.force_login(self.user)

    def payload(self, action="receive", **line):
        exp = (timezone.localdate() + timedelta(days=365)).isoformat()
        l = {"product": self.p.pk, "quantity": "24", "unit_cost": "55.50", "batch_number": "LOT-9", "manufactured_on": "", "expires_on": exp}
        l.update(line)
        data = {"supplier": self.supplier.pk, "invoice_ref": "INV-1", "ordered_on": timezone.localdate().isoformat(), "notes": "",
                "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000",
                "action": action}
        data.update({f"lines-0-{k}": v for k, v in l.items()})
        return data

    def test_save_and_receive_creates_batch_and_movement(self):
        resp = self.client.post(reverse("purchasing:purchase_create"), self.payload())
        purchase = Purchase.objects.get()
        self.assertRedirects(resp, reverse("purchasing:purchase_detail", args=[purchase.pk]))
        self.assertEqual(purchase.status, "received")
        batch = Batch.objects.get()
        self.assertEqual((batch.quantity_on_hand, batch.batch_number, str(batch.unit_cost)), (24, "LOT-9", "55.50"))
        self.assertEqual(batch.supplier, self.supplier)
        self.assertEqual(StockMovement.objects.get().reference, purchase.number)
        self.p.refresh_from_db()
        self.assertEqual(str(self.p.purchase_price), "55.50")

    def test_draft_adds_no_stock_until_received(self):
        self.client.post(reverse("purchasing:purchase_create"), self.payload(action="draft"))
        purchase = Purchase.objects.get()
        self.assertEqual((purchase.status, Batch.objects.count()), ("draft", 0))
        self.client.post(reverse("purchasing:purchase_receive", args=[purchase.pk]))
        purchase.refresh_from_db()
        self.assertEqual((purchase.status, Batch.objects.get().quantity_on_hand), ("received", 24))
        # Receiving twice does nothing more.
        self.client.post(reverse("purchasing:purchase_receive", args=[purchase.pk]))
        self.assertEqual(Batch.objects.get().quantity_on_hand, 24)

    def test_expired_line_rejected(self):
        resp = self.client.post(reverse("purchasing:purchase_create"), self.payload(expires_on=timezone.localdate().isoformat()))
        self.assertContains(resp, "Already expired")
        self.assertFalse(Purchase.objects.exists())

    def test_cancel_draft(self):
        self.client.post(reverse("purchasing:purchase_create"), self.payload(action="draft"))
        purchase = Purchase.objects.get()
        self.client.post(reverse("purchasing:purchase_cancel", args=[purchase.pk]))
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "cancelled")
        resp = self.client.post(reverse("purchasing:purchase_receive", args=[purchase.pk]))
        self.assertEqual(Batch.objects.count(), 0)

    def test_cannot_use_other_business_supplier_or_product(self):
        other, obr = make_business("Other")
        osup = Supplier.objects.create(business=other, name="Theirs")
        op = make_product(other, "Theirs")
        data = self.payload(product=op.pk)
        data["supplier"] = osup.pk
        resp = self.client.post(reverse("purchasing:purchase_create"), data)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Purchase.objects.exists())
        self.assertEqual(self.client.get(reverse("purchasing:supplier_detail", args=[osup.pk])).status_code, 404)

    def test_attendant_blocked(self):
        att = make_user(self.b, self.br, User.Role.ATTENDANT)
        self.client.force_login(att)
        self.assertEqual(self.client.get(reverse("purchasing:purchases")).status_code, 403)

    def test_pages_render(self):
        self.client.post(reverse("purchasing:purchase_create"), self.payload())
        purchase = Purchase.objects.get()
        for name, args in [("purchasing:purchases", []), ("purchasing:purchase_create", []), ("purchasing:purchase_detail", [purchase.pk]),
                           ("purchasing:suppliers", []), ("purchasing:supplier_detail", [self.supplier.pk]), ("purchasing:supplier_create", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_supplier_name_unique_per_business(self):
        resp = self.client.post(reverse("purchasing:supplier_create"), {"name": "delta pharma", "is_active": "on"})
        self.assertContains(resp, "already have a supplier")
