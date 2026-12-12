"""Report builders. Each returns a Report: plain columns and rows that the HTML, Excel and PDF
renderers all share, so the three always agree."""
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDay, TruncMonth, TruncWeek
from django.utils import timezone

from accounts.models import User
from inventory import services as stock
from inventory.models import Batch, Product, StockMovement
from purchasing.models import Purchase, PurchaseLine
from sales.models import ReturnLine, Sale, SaleLine, SaleReturn

ZERO = Decimal("0")
DEC = DecimalField(max_digits=16, decimal_places=2)


@dataclass
class Column:
    key: str
    label: str
    kind: str = "text"  # text | int | money | date | code | percent


@dataclass
class Report:
    slug: str
    title: str
    description: str
    columns: list
    rows: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    period: str = ""
    params: dict = field(default_factory=dict)


@dataclass
class Params:
    date_from: date
    date_to: date
    group: str = "day"
    days: int = 90

    @classmethod
    def from_request(cls, request):
        today = timezone.localdate()

        def parse(name, default):
            try:
                return date.fromisoformat(request.GET.get(name, ""))
            except ValueError:
                return default

        d_from = parse("from", today.replace(day=1))
        d_to = parse("to", today)
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        group = request.GET.get("group", "day")
        if group not in ("day", "week", "month"):
            group = "day"
        try:
            days = max(1, min(730, int(request.GET.get("days", request.business.expiry_alert_days))))
        except ValueError:
            days = request.business.expiry_alert_days
        return cls(d_from, d_to, group, days)

    @property
    def label(self):
        if self.date_from == self.date_to:
            return self.date_from.strftime("%d %b %Y")
        return f"{self.date_from:%d %b %Y} to {self.date_to:%d %b %Y}"


def _in_range(qs, p, field_name="created_at"):
    return qs.filter(**{f"{field_name}__date__gte": p.date_from, f"{field_name}__date__lte": p.date_to})


def sales_summary(business, branch, p):
    trunc = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth}[p.group]
    sales = (_in_range(Sale.objects.for_business(business), p)
             .annotate(period=trunc("created_at")).values("period")
             .annotate(count=Count("id"), gross=Sum("subtotal"), discount=Sum("discount"), total=Sum("total"))
             .order_by("period"))
    refunds = (_in_range(SaleReturn.objects.for_business(business), p)
               .annotate(period=trunc("created_at")).values("period").annotate(refund=Sum("refund_amount")))
    refund_map = {r["period"]: r["refund"] for r in refunds}
    rows = OrderedDict()
    for s in sales:
        rows[s["period"]] = {"period": s["period"], "count": s["count"], "gross": s["gross"], "discount": s["discount"],
                             "refunds": refund_map.pop(s["period"], ZERO), "total": s["total"]}
    for period, refund in refund_map.items():
        rows[period] = {"period": period, "count": 0, "gross": ZERO, "discount": ZERO, "refunds": refund, "total": ZERO}
    out = []
    for period in sorted(rows):
        r = rows[period]
        r["net"] = r["total"] - r["refunds"]
        label_date = timezone.localtime(period).date() if hasattr(period, "tzinfo") and period.tzinfo else period
        if p.group == "day":
            r["period"] = label_date.strftime("%a %d %b %Y")
        elif p.group == "week":
            r["period"] = f"Week of {label_date:%d %b %Y}"
        else:
            r["period"] = label_date.strftime("%B %Y")
        out.append(r)
    cols = [Column("period", "Period"), Column("count", "Sales", "int"), Column("gross", "Gross sales", "money"),
            Column("discount", "Discounts", "money"), Column("refunds", "Refunds", "money"), Column("net", "Net revenue", "money")]
    totals = {c.key: sum((r[c.key] for r in out), ZERO if c.kind == "money" else 0) for c in cols[1:]}
    totals["period"] = "Total"
    return Report("sales", "Sales summary", f"Sales grouped by {p.group}, net of refunds.", cols, out, totals, p.label)


def profit(business, branch, p):
    lines = (SaleLine.objects.filter(sale__business=business, sale__created_at__date__gte=p.date_from,
                                     sale__created_at__date__lte=p.date_to)
             .values("product_id", "product_name")
             .annotate(qty=Sum("quantity"), revenue=Sum("line_total"), cost=Sum("cost_total")))
    returned = (ReturnLine.objects.filter(sale_line__sale__business=business, sale_line__sale__created_at__date__gte=p.date_from,
                                          sale_line__sale__created_at__date__lte=p.date_to)
                .values("sale_line__product_id")
                .annotate(qty=Sum("quantity"), amount=Sum("amount"), cost=Sum("cost_amount")))
    ret = {r["sale_line__product_id"]: r for r in returned}
    by_product = OrderedDict()
    for l in lines:
        row = by_product.setdefault(l["product_id"], {"product": l["product_name"], "qty": 0, "revenue": ZERO, "cost": ZERO})
        row["qty"] += l["qty"]
        row["revenue"] += l["revenue"]
        row["cost"] += l["cost"]
    rows = []
    for pid, row in by_product.items():
        r = ret.get(pid)
        if r:
            row["qty"] -= r["qty"]
            row["revenue"] -= r["amount"]
            row["cost"] -= r["cost"]
        row["profit"] = row["revenue"] - row["cost"]
        row["margin"] = (row["profit"] / row["revenue"] * 100).quantize(Decimal("0.1")) if row["revenue"] else ZERO
        rows.append(row)
    rows.sort(key=lambda r: r["profit"], reverse=True)
    cols = [Column("product", "Product"), Column("qty", "Units sold (net)", "int"), Column("revenue", "Revenue", "money"),
            Column("cost", "Cost of goods", "money"), Column("profit", "Gross profit", "money"), Column("margin", "Margin", "percent")]
    totals = {"product": "Total", "qty": sum(r["qty"] for r in rows), "revenue": sum((r["revenue"] for r in rows), ZERO),
              "cost": sum((r["cost"] for r in rows), ZERO)}
    totals["profit"] = totals["revenue"] - totals["cost"]
    totals["margin"] = (totals["profit"] / totals["revenue"] * 100).quantize(Decimal("0.1")) if totals["revenue"] else ZERO
    return Report("profit", "Revenue and profit", "Revenue after discounts and refunds, less the batch cost of the units sold.", cols, rows, totals, p.label)


def valuation(business, branch, p):
    today = timezone.localdate()
    value = ExpressionWrapper(F("quantity_on_hand") * F("unit_cost"), output_field=DEC)
    retail = ExpressionWrapper(F("quantity_on_hand") * F("product__selling_price"), output_field=DEC)
    qs = (Batch.objects.for_business(business).filter(branch=branch, quantity_on_hand__gt=0, expires_on__gt=today)
          .values("product_id", "product__brand_name", "product__strength", "product__dosage_form", "product__unit")
          .annotate(qty=Sum("quantity_on_hand"), cost=Sum(value), retail=Sum(retail))
          .order_by("product__brand_name", "product__strength"))
    forms = dict(Product.DosageForm.choices)
    rows = [{"product": " ".join(x for x in [r["product__brand_name"], r["product__strength"], forms.get(r["product__dosage_form"], "").lower()] if x),
             "qty": r["qty"], "unit": r["product__unit"], "cost": r["cost"], "retail": r["retail"],
             "margin": r["retail"] - r["cost"]} for r in qs]
    cols = [Column("product", "Product"), Column("qty", "Sellable units", "int"), Column("unit", "Unit"),
            Column("cost", "Value at cost", "money"), Column("retail", "Value at selling price", "money"),
            Column("margin", "Potential margin", "money")]
    totals = {"product": "Total", "qty": sum(r["qty"] for r in rows), "unit": "",
              "cost": sum((r["cost"] for r in rows), ZERO), "retail": sum((r["retail"] for r in rows), ZERO)}
    totals["margin"] = totals["retail"] - totals["cost"]
    return Report("valuation", "Inventory valuation", f"Sellable (unexpired) stock in {branch.name} as of {today:%d %b %Y}. Expired stock is excluded.",
                  cols, rows, totals, f"As of {today:%d %b %Y}")


def low_stock(business, branch, p):
    qs = (stock.annotate_stock(Product.objects.for_business(business).filter(status=Product.Status.ACTIVE), branch)
          .filter(sellable_qty__lte=F("reorder_level")).select_related("preferred_supplier").order_by("sellable_qty", "brand_name"))
    rows = [{"product": x.display_name, "qty": x.sellable_qty, "reorder": x.reorder_level,
             "shortfall": max(0, x.reorder_level - x.sellable_qty), "expired": x.expired_qty,
             "supplier": x.preferred_supplier.name if x.preferred_supplier else "None"} for x in qs]
    cols = [Column("product", "Product"), Column("qty", "Sellable", "int"), Column("reorder", "Reorder level", "int"),
            Column("shortfall", "Below reorder by", "int"), Column("expired", "Expired on hand", "int"), Column("supplier", "Preferred supplier")]
    return Report("low-stock", "Low stock", "Active products at or below their reorder level. Expired stock does not count as available.",
                  cols, rows, {}, f"As of {timezone.localdate():%d %b %Y}")


def expiry(business, branch, p):
    today = timezone.localdate()
    limit = today + timedelta(days=p.days)
    qs = (Batch.objects.for_business(business).filter(branch=branch, quantity_on_hand__gt=0, expires_on__lte=limit)
          .select_related("product", "supplier").order_by("expires_on"))
    rows = []
    for b in qs:
        days = (b.expires_on - today).days
        rows.append({"product": b.product.display_name, "batch": b.batch_number, "expires": b.expires_on,
                     "days": days, "state": "Expired" if days <= 0 else "Expiring", "qty": b.quantity_on_hand,
                     "value": b.quantity_on_hand * b.unit_cost, "supplier": b.supplier.name if b.supplier else ""})
    cols = [Column("product", "Product"), Column("batch", "Batch", "code"), Column("expires", "Expiry", "date"),
            Column("days", "Days left", "int"), Column("state", "State"), Column("qty", "On hand", "int"),
            Column("value", "Value at cost", "money"), Column("supplier", "Supplier")]
    totals = {"product": "Total", "qty": sum(r["qty"] for r in rows), "value": sum((r["value"] for r in rows), ZERO)}
    return Report("expiry", "Expiring and expired stock", f"Batches with stock that have expired or expire within {p.days} days.",
                  cols, rows, totals, f"To {limit:%d %b %Y}")


def movements(business, branch, p):
    qs = (_in_range(StockMovement.objects.for_business(business), p)
          .select_related("product", "batch", "user").order_by("created_at", "id"))
    rows = [{"when": timezone.localtime(m.created_at).strftime("%d %b %Y %H:%M"), "product": m.product.display_name,
             "batch": m.batch.batch_number, "kind": m.get_kind_display(), "qty": m.quantity, "balance": m.balance_after,
             "reference": m.reference, "user": m.user.full_name if m.user else "", "note": m.note} for m in qs[:5000]]
    by_kind = defaultdict(int)
    for r in rows:
        by_kind[r["kind"]] += r["qty"]
    cols = [Column("when", "When"), Column("product", "Product"), Column("batch", "Batch", "code"), Column("kind", "Change"),
            Column("qty", "Quantity", "int"), Column("balance", "Batch balance", "int"), Column("reference", "Reference"),
            Column("user", "By"), Column("note", "Note")]
    desc = "Every stock change in the period. " + ", ".join(f"{k}: {v:+d}" for k, v in sorted(by_kind.items()))
    return Report("movements", "Stock movements", desc, cols, rows, {}, p.label)


def purchases(business, branch, p):
    value = ExpressionWrapper(F("lines__quantity") * F("lines__unit_cost"), output_field=DEC)
    qs = (Purchase.objects.for_business(business).filter(status=Purchase.Status.RECEIVED,
                                                         received_on__gte=p.date_from, received_on__lte=p.date_to)
          .values("supplier__name")
          .annotate(count=Count("id", distinct=True), units=Coalesce(Sum("lines__quantity"), Value(0)), cost=Coalesce(Sum(value), Value(ZERO, output_field=DEC)))
          .order_by("-cost"))
    rows = [{"supplier": r["supplier__name"], "count": r["count"], "units": r["units"], "cost": r["cost"]} for r in qs]
    cols = [Column("supplier", "Supplier"), Column("count", "Purchases received", "int"), Column("units", "Units", "int"),
            Column("cost", "Cost", "money")]
    totals = {"supplier": "Total", "count": sum(r["count"] for r in rows), "units": sum(r["units"] for r in rows),
              "cost": sum((r["cost"] for r in rows), ZERO)}
    return Report("purchases", "Purchases by supplier", "Purchases received in the period, by supplier.", cols, rows, totals, p.label)


def attendants(business, branch, p):
    sales = (_in_range(Sale.objects.for_business(business), p).values("cashier_id")
             .annotate(count=Count("id"), total=Sum("total"), discount=Sum("discount")))
    units = (SaleLine.objects.filter(sale__business=business, sale__created_at__date__gte=p.date_from,
                                     sale__created_at__date__lte=p.date_to)
             .values("sale__cashier_id").annotate(units=Sum("quantity")))
    unit_map = {u["sale__cashier_id"]: u["units"] for u in units}
    refunds = (_in_range(SaleReturn.objects.for_business(business), p).values("processed_by_id")
               .annotate(count=Count("id"), amount=Sum("refund_amount")))
    refund_map = {r["processed_by_id"]: r for r in refunds}
    supervised = (_in_range(Sale.objects.for_business(business), p).exclude(supervising_pharmacist=None)
                  .values("supervising_pharmacist_id").annotate(n=Count("id")))
    sup_map = {s["supervising_pharmacist_id"]: s["n"] for s in supervised}
    users = {u.id: u for u in User.objects.filter(business=business)}
    ids = set(s["cashier_id"] for s in sales) | set(refund_map) | set(sup_map)
    sale_map = {s["cashier_id"]: s for s in sales}
    rows = []
    for uid in ids:
        u = users.get(uid)
        s = sale_map.get(uid, {})
        r = refund_map.get(uid, {})
        rows.append({"name": u.full_name if u else "Unknown", "role": u.get_role_display() if u else "",
                     "count": s.get("count", 0), "units": unit_map.get(uid, 0), "total": s.get("total") or ZERO,
                     "discount": s.get("discount") or ZERO, "returns": r.get("count", 0), "refunds": r.get("amount") or ZERO,
                     "supervised": sup_map.get(uid, 0)})
    rows.sort(key=lambda x: x["total"], reverse=True)
    cols = [Column("name", "Staff member"), Column("role", "Role"), Column("count", "Sales", "int"), Column("units", "Units sold", "int"),
            Column("total", "Sales value", "money"), Column("discount", "Discounts given", "money"),
            Column("returns", "Returns processed", "int"), Column("refunds", "Refunds paid", "money"),
            Column("supervised", "Rx sales supervised", "int")]
    totals = {"name": "Total", "role": ""}
    for c in cols[2:]:
        totals[c.key] = sum((r[c.key] for r in rows), ZERO if c.kind == "money" else 0)
    return Report("attendants", "Staff sales activity", "Sales, discounts, returns and prescription supervision per staff member.", cols, rows, totals, p.label)


REPORTS = OrderedDict([
    ("sales", (sales_summary, "Sales summary", "Daily, weekly or monthly sales, discounts and refunds.", True)),
    ("profit", (profit, "Revenue and profit", "Revenue, cost of goods and gross profit per product.", True)),
    ("valuation", (valuation, "Inventory valuation", "Sellable stock at cost and at selling price.", False)),
    ("low-stock", (low_stock, "Low stock", "Products at or below their reorder level.", False)),
    ("expiry", (expiry, "Expiring and expired stock", "Batches that have expired or expire soon.", False)),
    ("movements", (movements, "Stock movements", "Every receipt, sale, return, adjustment and write-off.", True)),
    ("purchases", (purchases, "Purchases by supplier", "Stock received and its cost, per supplier.", True)),
    ("attendants", (attendants, "Staff sales activity", "Sales, discounts and returns per staff member.", True)),
])
