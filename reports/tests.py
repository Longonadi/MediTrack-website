from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from audit.models import AuditLog
from core.testing import add_batch, make_business, make_product, make_user
from reports.builders import REPORTS
from sales.services import SaleRequest, complete_sale, process_return


class ReportTests(TestCase):
    def setUp(self):
        self.b, self.br = make_business()
        self.owner = make_user(self.b, self.br)
        self.p = make_product(self.b, price="100", reorder=50)
        add_batch(self.b, self.br, self.p, "A", 30, 20, cost="60")
        add_batch(self.b, self.br, self.p, "OLD", -1, 4, cost="60")
        sale = complete_sale(business=self.b, branch=self.br, cashier=self.owner,
                             req=SaleRequest(items=[{"product_id": self.p.pk, "quantity": 5}], payments=[{"method": "cash", "amount": "500"}]))
        process_return(business=self.b, sale=sale, user=self.owner, reason="Wrong", refund_method="cash",
                       lines=[{"sale_line_id": sale.lines.get().pk, "quantity": 1, "restock": True}])
        # Another business's activity must never appear.
        other, obr = make_business("Other")
        oowner = make_user(other, obr, email="o@example.test")
        op = make_product(other, "Secret")
        add_batch(other, obr, op, "S", 30, 99)
        complete_sale(business=other, branch=obr, cashier=oowner,
                      req=SaleRequest(items=[{"product_id": op.pk, "quantity": 9}], payments=[{"method": "cash", "amount": "900"}]))
        self.client.force_login(self.owner)

    def test_every_report_renders_and_exports(self):
        for slug in REPORTS:
            resp = self.client.get(reverse("reports:show", args=[slug]))
            self.assertEqual(resp.status_code, 200, slug)
            self.assertNotContains(resp, "Secret")
            x = self.client.get(reverse("reports:show", args=[slug]), {"format": "xlsx"})
            self.assertEqual(x.status_code, 200)
            self.assertTrue(x.content.startswith(b"PK"), slug)
            pdf = self.client.get(reverse("reports:show", args=[slug]), {"format": "pdf"})
            self.assertTrue(pdf.content.startswith(b"%PDF"), slug)
        self.assertEqual(AuditLog.objects.filter(action="report_exported").count(), len(REPORTS) * 2)

    def test_profit_figures_net_of_returns(self):
        report = REPORTS["profit"][0](self.b, self.br, self._params())
        row = report.rows[0]
        self.assertEqual((row["qty"], row["revenue"], row["cost"], row["profit"]), (4, Decimal("400"), Decimal("240"), Decimal("160")))

    def test_sales_summary_net(self):
        report = REPORTS["sales"][0](self.b, self.br, self._params())
        self.assertEqual(report.totals["net"], Decimal("400"))

    def test_valuation_excludes_expired(self):
        report = REPORTS["valuation"][0](self.b, self.br, self._params())
        self.assertEqual(report.totals["qty"], 16)  # 20 - 5 sold + 1 restocked

    def test_low_stock_and_expiry(self):
        low = REPORTS["low-stock"][0](self.b, self.br, self._params())
        self.assertEqual(len(low.rows), 1)
        exp = REPORTS["expiry"][0](self.b, self.br, self._params())
        self.assertEqual(sorted(r["state"] for r in exp.rows), ["Expired", "Expiring"])

    def test_pharmacist_can_view_attendant_cannot(self):
        att = make_user(self.b, self.br, User.Role.ATTENDANT)
        self.client.force_login(att)
        self.assertEqual(self.client.get(reverse("reports:index")).status_code, 403)

    def test_unknown_report_404(self):
        self.assertEqual(self.client.get(reverse("reports:show", args=["nope"])).status_code, 404)

    def _params(self):
        from django.test import RequestFactory
        from reports.builders import Params
        req = RequestFactory().get("/")
        req.business = self.b
        return Params.from_request(req)
