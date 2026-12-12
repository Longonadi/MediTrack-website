from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Business, User
from core.testing import PASSWORD, add_batch, make_business, make_product, make_user, schedule
from inventory import services as stock
from inventory.models import Batch, Product, StockMovement


class FefoTests(TestCase):
    def setUp(self):
        self.b, self.branch = make_business()
        self.user = make_user(self.b, self.branch)
        self.p = make_product(self.b)

    def test_allocates_earliest_expiry_first(self):
        late = add_batch(self.b, self.branch, self.p, "LATE", 300, 10)
        early = add_batch(self.b, self.branch, self.p, "EARLY", 30, 4)
        with transaction.atomic():
            picks = stock.allocate_fefo(self.b, self.branch, self.p, 6)
        self.assertEqual([(a.batch.pk, a.quantity) for a in picks], [(early.pk, 4), (late.pk, 2)])

    def test_expired_batches_are_never_allocated(self):
        add_batch(self.b, self.branch, self.p, "OLD", -5, 50)
        good = add_batch(self.b, self.branch, self.p, "GOOD", 100, 3)
        with transaction.atomic():
            picks = stock.allocate_fefo(self.b, self.branch, self.p, 3)
        self.assertEqual([a.batch.pk for a in picks], [good.pk])
        with self.assertRaises(stock.StockError), transaction.atomic():
            stock.allocate_fefo(self.b, self.branch, self.p, 4)

    def test_batch_expiring_today_counts_as_expired(self):
        add_batch(self.b, self.branch, self.p, "TODAY", 0, 10)
        with self.assertRaises(stock.StockError), transaction.atomic():
            stock.allocate_fefo(self.b, self.branch, self.p, 1)

    def test_insufficient_stock_rejected(self):
        add_batch(self.b, self.branch, self.p, "A", 100, 2)
        with self.assertRaises(stock.StockError), transaction.atomic():
            stock.allocate_fefo(self.b, self.branch, self.p, 3)

    def test_annotate_stock_excludes_expired(self):
        add_batch(self.b, self.branch, self.p, "OLD", -1, 7)
        add_batch(self.b, self.branch, self.p, "NEW", 50, 5)
        p = stock.annotate_stock(Product.objects.filter(pk=self.p.pk), self.branch).get()
        self.assertEqual((p.sellable_qty, p.expired_qty), (5, 7))


class ReceiveAndAdjustTests(TestCase):
    def setUp(self):
        self.b, self.branch = make_business()
        self.user = make_user(self.b, self.branch)
        self.p = make_product(self.b)

    def test_receive_writes_movement(self):
        batch = add_batch(self.b, self.branch, self.p, "LOT1", 90, 12, user=self.user)
        m = StockMovement.objects.get(batch=batch)
        self.assertEqual((m.kind, m.quantity, m.balance_after), ("receipt", 12, 12))

    def test_receiving_same_lot_tops_up(self):
        add_batch(self.b, self.branch, self.p, "LOT1", 90, 10, cost="40")
        batch = add_batch(self.b, self.branch, self.p, "LOT1", 90, 10, cost="60")
        self.assertEqual(Batch.objects.count(), 1)
        self.assertEqual(batch.quantity_on_hand, 20)
        self.assertEqual(batch.unit_cost, Decimal("50.00"))

    def test_cannot_receive_expired_stock(self):
        with self.assertRaises(stock.StockError):
            stock.receive(business=self.b, branch=self.branch, product=self.p, batch_number="X",
                          expires_on=timezone.localdate(), quantity=5, unit_cost=Decimal("1"), user=self.user)

    def test_manufacture_after_expiry_rejected(self):
        today = timezone.localdate()
        with self.assertRaises(stock.StockError):
            stock.receive(business=self.b, branch=self.branch, product=self.p, batch_number="X",
                          expires_on=today + timedelta(days=30), manufactured_on=today + timedelta(days=40),
                          quantity=5, unit_cost=Decimal("1"), user=self.user)

    def test_ppmv_cannot_receive_prescription_only(self):
        ppmv, branch = make_business("Vendor", Business.Type.PPMV)
        pom = make_product(ppmv, "Amoxil", "POM")
        with self.assertRaises(stock.StockError):
            add_batch(ppmv, branch, pom, "A", 90, 5)

    def test_adjust_cannot_go_negative_and_needs_reason(self):
        batch = add_batch(self.b, self.branch, self.p, "LOT1", 90, 5)
        with self.assertRaises(stock.StockError):
            stock.adjust(business=self.b, batch=batch, write_off=6, reason="damaged", user=self.user)
        with self.assertRaises(stock.StockError):
            stock.adjust(business=self.b, batch=batch, new_quantity=3, reason="  ", user=self.user)
        m = stock.adjust(business=self.b, batch=batch, new_quantity=3, reason="recount", user=self.user)
        self.assertEqual((m.quantity, m.balance_after), (-2, 3))

    def test_database_blocks_negative_quantity(self):
        batch = add_batch(self.b, self.branch, self.p, "LOT1", 90, 5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Batch.objects.filter(pk=batch.pk).update(quantity_on_hand=-1)


class InventoryViewTests(TestCase):
    def setUp(self):
        self.b, self.branch = make_business()
        self.owner = make_user(self.b, self.branch)
        self.attendant = make_user(self.b, self.branch, User.Role.ATTENDANT)
        self.client.force_login(self.owner)

    def _product_data(self, **kw):
        data = {"brand_name": "Panadol", "generic_name": "Paracetamol", "strength": "500 mg", "dosage_form": "tablet",
                "unit": "pack", "schedule": schedule("OTC").pk, "purchase_price": "50", "selling_price": "100",
                "reorder_level": "5", "status": "active", "barcode": "123"}
        data.update(kw)
        return data

    def test_create_product(self):
        resp = self.client.post(reverse("inventory:product_create"), self._product_data(new_category="Pain"))
        p = Product.objects.get(brand_name="Panadol")
        self.assertRedirects(resp, reverse("inventory:product_detail", args=[p.pk]))
        self.assertEqual((p.business, p.category.name), (self.b, "Pain"))

    def test_barcode_unique_per_business_only(self):
        make_product(self.b, "Existing", barcode="123")
        resp = self.client.post(reverse("inventory:product_create"), self._product_data())
        self.assertContains(resp, "already used by")
        other, _ = make_business("Other")
        make_product(other, "Theirs", barcode="999")
        resp = self.client.post(reverse("inventory:product_create"), self._product_data(barcode="999"))
        self.assertEqual(resp.status_code, 302)

    def test_ppmv_cannot_choose_prescription_schedule(self):
        ppmv, branch = make_business("Vendor", Business.Type.PPMV)
        owner = make_user(ppmv, branch, email="v@example.test")
        self.client.force_login(owner)
        resp = self.client.post(reverse("inventory:product_create"), self._product_data(schedule=schedule("POM").pk))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Product.objects.filter(business=ppmv).exists())

    def test_attendant_cannot_manage_products_or_adjust(self):
        p = make_product(self.b)
        batch = add_batch(self.b, self.branch, p, "L", 90, 5)
        self.client.force_login(self.attendant)
        self.assertEqual(self.client.get(reverse("inventory:product_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("inventory:batch_adjust", args=[batch.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("inventory:products")).status_code, 200)

    def test_other_business_records_return_404(self):
        other, obranch = make_business("Other")
        p = make_product(other, "Theirs")
        batch = add_batch(other, obranch, p, "THEIRS", 90, 5)
        for url in [reverse("inventory:product_detail", args=[p.pk]), reverse("inventory:product_edit", args=[p.pk]),
                    reverse("inventory:batch_adjust", args=[batch.pk])]:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        resp = self.client.get(reverse("inventory:search_api"), {"q": "Theirs"})
        self.assertEqual(resp.json()["results"], [])

    def test_receive_form_and_adjust_view(self):
        p = make_product(self.b)
        exp = (timezone.localdate() + timedelta(days=200)).isoformat()
        resp = self.client.post(reverse("inventory:batch_receive"), {"product": p.pk, "batch_number": "B1", "expires_on": exp,
                                                                     "quantity": "10", "unit_cost": "40"})
        self.assertEqual(resp.status_code, 302)
        batch = Batch.objects.get(product=p)
        resp = self.client.post(reverse("inventory:batch_adjust", args=[batch.pk]), {"mode": "write_off", "quantity": "2", "reason": "Broken"})
        self.assertEqual(resp.status_code, 302)
        batch.refresh_from_db()
        self.assertEqual(batch.quantity_on_hand, 8)

    def test_pages_render(self):
        p = make_product(self.b)
        add_batch(self.b, self.branch, p, "L1", 20, 5)
        add_batch(self.b, self.branch, p, "L0", -2, 1)
        for name, args in [("inventory:products", []), ("inventory:product_detail", [p.pk]), ("inventory:batches", []),
                           ("inventory:movements", []), ("inventory:batch_receive", []), ("inventory:product_create", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        resp = self.client.get(reverse("inventory:batches"), {"state": "expired"})
        self.assertContains(resp, "L0")
        self.assertNotContains(resp, "L1<")
