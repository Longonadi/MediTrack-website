import json
import uuid
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Business, User
from audit.models import AuditLog
from core.testing import PASSWORD, add_batch, make_business, make_product, make_user
from inventory.models import Batch, StockMovement
from sales.models import Sale, SaleAllocation
from sales.services import SaleError, SaleRequest, complete_sale, process_return

RX = {"patient_name": "A Patient", "prescriber_name": "Dr B", "prescriber_reg_no": "MD-1",
      "issued_on": timezone.localdate().isoformat()}


def cash(amount):
    return [{"method": "cash", "amount": str(amount)}]


class SaleServiceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.b, self.branch = make_business()
        self.owner = make_user(self.b, self.branch)
        self.attendant = make_user(self.b, self.branch, User.Role.ATTENDANT)
        self.pharmacist = make_user(self.b, self.branch, User.Role.PHARMACIST)
        self.otc = make_product(self.b, "Paracetamol", price="100")
        self.pom = make_product(self.b, "Amoxil", "POM", price="500")
        self.pharm = make_product(self.b, "Loratadine", "PHARM", price="300")

    def sell(self, user, items, payments=None, **kw):
        return complete_sale(business=self.b, branch=self.branch, cashier=user,
                             req=SaleRequest(items=items, payments=payments or cash(100000), **kw))

    def test_sale_uses_fefo_and_records_allocations(self):
        late = add_batch(self.b, self.branch, self.otc, "LATE", 300, 10, cost="40")
        early = add_batch(self.b, self.branch, self.otc, "EARLY", 20, 3, cost="30")
        sale = self.sell(self.attendant, [{"product_id": self.otc.pk, "quantity": 5}], cash(500))
        allocs = list(SaleAllocation.objects.filter(line__sale=sale).values_list("batch_id", "quantity"))
        self.assertEqual(allocs, [(early.pk, 3), (late.pk, 2)])
        early.refresh_from_db(); late.refresh_from_db()
        self.assertEqual((early.quantity_on_hand, late.quantity_on_hand), (0, 8))
        self.assertEqual(sale.total, Decimal("500"))
        self.assertEqual(sale.cost_total, Decimal("170.00"))
        self.assertEqual(StockMovement.objects.filter(kind="sale").count(), 2)
        self.assertTrue(AuditLog.objects.filter(action="sale_completed", object_id=str(sale.pk)).exists())

    def test_expired_stock_cannot_be_sold(self):
        add_batch(self.b, self.branch, self.otc, "OLD", -3, 50)
        with self.assertRaises(SaleError) as ctx:
            self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 1}])
        self.assertIn("out of sellable stock", ctx.exception.errors[0])

    def test_never_negative_stock_and_nothing_written_on_failure(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 2)
        with self.assertRaises(SaleError):
            self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 3}])
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(Batch.objects.get().quantity_on_hand, 2)

    def test_prices_come_from_database(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 5)
        sale = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 2, "price": "1"}], cash(200))
        self.assertEqual(sale.total, Decimal("200"))

    def test_payment_must_cover_total_and_change_only_from_cash(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 5)
        with self.assertRaises(SaleError):
            self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 2}], cash(150))
        with self.assertRaises(SaleError):
            self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 2}], [{"method": "transfer", "amount": "300"}])
        sale = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 2}], cash(500))
        self.assertEqual(sale.change_given, Decimal("300"))

    def test_prescription_required_for_pom(self):
        add_batch(self.b, self.branch, self.pom, "A", 100, 5)
        with self.assertRaises(SaleError) as ctx:
            self.sell(self.pharmacist, [{"product_id": self.pom.pk, "quantity": 1}])
        self.assertIn("Prescription details are missing", ctx.exception.errors[0])
        sale = self.sell(self.pharmacist, [{"product_id": self.pom.pk, "quantity": 1}], prescription=RX)
        self.assertEqual(sale.supervising_pharmacist, self.pharmacist)
        self.assertEqual(sale.prescription.prescriber_reg_no, "MD-1")

    def test_future_prescription_date_rejected(self):
        add_batch(self.b, self.branch, self.pom, "A", 100, 5)
        future = dict(RX, issued_on=(timezone.localdate().replace(year=timezone.localdate().year + 1)).isoformat())
        with self.assertRaises(SaleError):
            self.sell(self.pharmacist, [{"product_id": self.pom.pk, "quantity": 1}], prescription=future)

    def test_attendant_needs_pharmacist_approval(self):
        add_batch(self.b, self.branch, self.pom, "A", 100, 5)
        items = [{"product_id": self.pom.pk, "quantity": 1}]
        with self.assertRaises(SaleError):
            self.sell(self.attendant, items, prescription=RX)
        with self.assertRaises(SaleError):
            self.sell(self.attendant, items, prescription=RX, supervisor_email=self.pharmacist.email, supervisor_password="wrong")
        # Owner who is not a registered pharmacist cannot approve.
        with self.assertRaises(SaleError):
            self.sell(self.attendant, items, prescription=RX, supervisor_email=self.owner.email, supervisor_password=PASSWORD)
        sale = self.sell(self.attendant, items, prescription=RX, supervisor_email=self.pharmacist.email, supervisor_password=PASSWORD)
        self.assertEqual((sale.cashier, sale.supervising_pharmacist), (self.attendant, self.pharmacist))

    def test_pharmacist_from_another_business_cannot_approve(self):
        other, obranch = make_business("Other")
        outsider = make_user(other, obranch, User.Role.PHARMACIST, email="outsider@example.test")
        add_batch(self.b, self.branch, self.pharm, "A", 100, 5)
        with self.assertRaises(SaleError):
            self.sell(self.attendant, [{"product_id": self.pharm.pk, "quantity": 1}],
                      supervisor_email=outsider.email, supervisor_password=PASSWORD)

    def test_pharmacy_medicine_needs_pharmacist_but_not_prescription(self):
        add_batch(self.b, self.branch, self.pharm, "A", 100, 5)
        with self.assertRaises(SaleError):
            self.sell(self.attendant, [{"product_id": self.pharm.pk, "quantity": 1}])
        sale = self.sell(self.pharmacist, [{"product_id": self.pharm.pk, "quantity": 1}])
        self.assertIsNone(sale.prescription)

    def test_approval_lockout_after_repeated_failures(self):
        add_batch(self.b, self.branch, self.pharm, "A", 100, 5)
        items = [{"product_id": self.pharm.pk, "quantity": 1}]
        for _ in range(5):
            with self.assertRaises(SaleError):
                self.sell(self.attendant, items, supervisor_email=self.pharmacist.email, supervisor_password="nope")
        with self.assertRaises(SaleError) as ctx:
            self.sell(self.attendant, items, supervisor_email=self.pharmacist.email, supervisor_password=PASSWORD)
        self.assertIn("Too many", ctx.exception.errors[0])

    def test_ppmv_cannot_sell_prescription_only(self):
        ppmv, branch = make_business("Vendor", Business.Type.PPMV)
        owner = make_user(ppmv, branch, email="ppmv@example.test")
        pom = make_product(ppmv, "Amoxil", "POM")
        # Stock arrived before a schedule change; the sale must still be refused.
        Batch.objects.create(business=ppmv, product=pom, branch=branch, batch_number="X", quantity_received=5,
                             quantity_on_hand=5, expires_on=timezone.localdate().replace(year=timezone.localdate().year + 1))
        with self.assertRaises(SaleError) as ctx:
            complete_sale(business=ppmv, branch=branch, cashier=owner, req=SaleRequest(
                items=[{"product_id": pom.pk, "quantity": 1}], payments=cash(1000), prescription=RX))
        self.assertIn("not permitted", ctx.exception.errors[0])

    def test_discount_limits_by_role(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 50)
        items = [{"product_id": self.otc.pk, "quantity": 10}]  # subtotal 1000
        with self.assertRaises(SaleError):
            self.sell(self.attendant, items, discount="10")   # attendant limit 0%
        with self.assertRaises(SaleError):
            self.sell(self.pharmacist, items, discount="101")  # pharmacist limit 10%
        sale = self.sell(self.pharmacist, items, discount="100")
        self.assertEqual(sale.total, Decimal("900"))
        sale = self.sell(self.owner, items, discount="500")
        self.assertEqual(sale.total, Decimal("500"))
        self.b.attendant_max_discount = Decimal("5")
        self.b.save()
        self.attendant.refresh_from_db()
        self.assertEqual(self.sell(self.attendant, items, discount="50").total, Decimal("950"))

    def test_discount_split_across_lines_sums_exactly(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 50)
        add_batch(self.b, self.branch, self.pharm, "B", 100, 50)
        sale = self.sell(self.pharmacist, [{"product_id": self.otc.pk, "quantity": 1}, {"product_id": self.pharm.pk, "quantity": 1}], discount="33.33")
        self.assertEqual(sum(l.line_total for l in sale.lines.all()), sale.total)

    def test_idempotent_resubmission(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 5)
        key = str(uuid.uuid4())
        s1 = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 1}], client_uuid=key)
        s2 = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 1}], client_uuid=key)
        self.assertEqual(s1.pk, s2.pk)
        self.assertEqual(Batch.objects.get().quantity_on_hand, 4)

    def test_sale_numbers_are_sequential_per_business(self):
        add_batch(self.b, self.branch, self.otc, "A", 100, 5)
        s1 = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 1}])
        s2 = self.sell(self.owner, [{"product_id": self.otc.pk, "quantity": 1}])
        self.assertEqual((s1.number, s2.number), ("S-000001", "S-000002"))

    def test_other_business_product_rejected(self):
        other, obranch = make_business("Other")
        theirs = make_product(other, "Theirs")
        add_batch(other, obranch, theirs, "T", 100, 5)
        with self.assertRaises(SaleError):
            self.sell(self.owner, [{"product_id": theirs.pk, "quantity": 1}])


class ReturnTests(TestCase):
    def setUp(self):
        self.b, self.branch = make_business()
        self.owner = make_user(self.b, self.branch)
        self.p = make_product(self.b, price="100")
        self.batch = add_batch(self.b, self.branch, self.p, "A", 100, 10, cost="40")
        self.sale = complete_sale(business=self.b, branch=self.branch, cashier=self.owner, req=SaleRequest(
            items=[{"product_id": self.p.pk, "quantity": 3}], payments=cash(300), discount="30"))
        self.line = self.sale.lines.get()

    def ret(self, qty, restock=True, reason="Wrong item"):
        return process_return(business=self.b, sale=self.sale, user=self.owner, reason=reason, refund_method="cash",
                              lines=[{"sale_line_id": self.line.pk, "quantity": qty, "restock": restock}])

    def test_partial_then_full_return_refunds_exactly_what_was_paid(self):
        r1 = self.ret(1)
        self.assertEqual(r1.refund_amount, Decimal("90.00"))
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_on_hand, 8)
        r2 = self.ret(2, restock=False)
        self.assertEqual(r1.refund_amount + r2.refund_amount, self.sale.total)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_on_hand, 8)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, Sale.Status.RETURNED)

    def test_cannot_return_more_than_sold(self):
        self.ret(2)
        with self.assertRaises(SaleError):
            self.ret(2)

    def test_reason_required(self):
        with self.assertRaises(SaleError):
            self.ret(1, reason="")

    def test_expired_batch_not_restocked(self):
        Batch.objects.filter(pk=self.batch.pk).update(expires_on=timezone.localdate())
        self.ret(1, restock=True)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.quantity_on_hand, 7)

    def test_attendant_cannot_open_return_page(self):
        attendant = make_user(self.b, self.branch, User.Role.ATTENDANT)
        self.client.force_login(attendant)
        self.assertEqual(self.client.get(reverse("sales:sale_return", args=[self.sale.pk])).status_code, 403)


class PosViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.b, self.branch = make_business()
        self.attendant = make_user(self.b, self.branch, User.Role.ATTENDANT)
        self.p = make_product(self.b, price="250", barcode="6150000000017")
        add_batch(self.b, self.branch, self.p, "A", 100, 5)
        self.client.force_login(self.attendant)

    def post(self, payload):
        return self.client.post(reverse("sales:pos_complete"), json.dumps(payload), content_type="application/json")

    def test_complete_via_json(self):
        resp = self.post({"items": [{"product_id": self.p.pk, "quantity": 2}], "payments": cash(500), "client_uuid": str(uuid.uuid4())})
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(self.client.get(data["receipt_url"]).status_code, 200)

    def test_errors_are_returned_and_audited(self):
        resp = self.post({"items": [{"product_id": self.p.pk, "quantity": 99}], "payments": cash(100000)})
        self.assertEqual(resp.status_code, 422)
        self.assertIn("sellable stock", resp.json()["errors"][0])
        self.assertTrue(AuditLog.objects.filter(action="sale_refused").exists())

    def test_bad_json(self):
        resp = self.client.post(reverse("sales:pos_complete"), "not json", content_type="application/json")
        self.assertEqual(resp.status_code, 400)

    def test_barcode_lookup(self):
        resp = self.client.get(reverse("inventory:search_api"), {"q": "6150000000017"})
        self.assertEqual(resp.json()["exact_id"], self.p.pk)

    def test_attendant_sees_only_own_sales(self):
        owner = make_user(self.b, self.branch)
        theirs = complete_sale(business=self.b, branch=self.branch, cashier=owner,
                               req=SaleRequest(items=[{"product_id": self.p.pk, "quantity": 1}], payments=cash(250)))
        self.assertEqual(self.client.get(reverse("sales:sale_detail", args=[theirs.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("sales:list")), theirs.number)

    def test_other_business_sale_is_404(self):
        other, obranch = make_business("Other")
        oowner = make_user(other, obranch, email="o@example.test")
        op = make_product(other)
        add_batch(other, obranch, op, "Z", 100, 5)
        sale = complete_sale(business=other, branch=obranch, cashier=oowner,
                             req=SaleRequest(items=[{"product_id": op.pk, "quantity": 1}], payments=cash(100)))
        owner = make_user(self.b, self.branch, email="mine@example.test")
        self.client.force_login(owner)
        for name in ("sales:sale_detail", "sales:receipt", "sales:sale_return"):
            self.assertEqual(self.client.get(reverse(name, args=[sale.pk])).status_code, 404, name)

    def test_pages_render(self):
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:list")).status_code, 200)
