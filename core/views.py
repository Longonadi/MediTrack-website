from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.utils import timezone

from inventory import services as stock
from inventory.models import Batch, Product
from purchasing.models import Purchase
from sales.models import Sale, SaleReturn

from .permissions import has_capability, require_capability

ZERO = Value(Decimal("0"), output_field=DecimalField(max_digits=14, decimal_places=2))


def home(request):
    if request.user.is_authenticated and request.user.business_id:
        return redirect("core:dashboard")
    return redirect("accounts:login")


def _sales_totals(sales_qs, returns_qs):
    s = sales_qs.aggregate(total=Coalesce(Sum("total"), ZERO), count=Count("id"), cost=Coalesce(Sum("cost_total"), ZERO))
    # Two separate aggregates: joining return lines would multiply refund_amount.
    r = returns_qs.aggregate(refund=Coalesce(Sum("refund_amount"), ZERO))
    r.update(returns_qs.aggregate(cost=Coalesce(Sum("lines__cost_amount"), ZERO)))
    return {"gross": s["total"], "count": s["count"], "refunds": r["refund"], "net": s["total"] - r["refund"],
            "profit": (s["total"] - r["refund"]) - (s["cost"] - r["cost"])}


@require_capability("dashboard.view")
def dashboard(request):
    b, branch = request.business, request.branch
    today = timezone.localdate()
    view_all = has_capability(request.user, "sales.view_all")

    sales = Sale.objects.for_business(b)
    returns = SaleReturn.objects.for_business(b)
    if not view_all:
        sales = sales.filter(cashier=request.user)
        returns = returns.filter(sale__cashier=request.user)

    today_totals = _sales_totals(sales.filter(created_at__date=today), returns.filter(created_at__date=today))
    yesterday = today - timedelta(days=1)
    yesterday_totals = _sales_totals(sales.filter(created_at__date=yesterday), returns.filter(created_at__date=yesterday))
    month_start = today.replace(day=1)
    month_totals = _sales_totals(sales.filter(created_at__date__gte=month_start), returns.filter(created_at__date__gte=month_start))

    products = stock.annotate_stock(Product.objects.for_business(b).filter(status=Product.Status.ACTIVE), branch)
    product_count = products.count()
    low = products.filter(sellable_qty__gt=0, sellable_qty__lte=F("reorder_level")).order_by("sellable_qty")
    out = products.filter(sellable_qty__lte=0)

    sellable = Batch.objects.for_business(b).filter(branch=branch, expires_on__gt=today, quantity_on_hand__gt=0)
    value_expr = ExpressionWrapper(F("quantity_on_hand") * F("unit_cost"), output_field=DecimalField(max_digits=16, decimal_places=2))
    stock_figs = sellable.aggregate(units=Coalesce(Sum("quantity_on_hand"), Value(0)), value=Coalesce(Sum(value_expr), ZERO))

    expiring = stock.expiring_batches(b, branch, today).select_related("product", "business").order_by("expires_on")
    expired = stock.expired_batches(b, branch, today).select_related("product", "business").order_by("expires_on")
    expired_figs = expired.aggregate(units=Coalesce(Sum("quantity_on_hand"), Value(0)), value=Coalesce(Sum(value_expr), ZERO))
    drafts = Purchase.objects.for_business(b).filter(status=Purchase.Status.DRAFT).select_related("supplier")

    alerts = []
    for batch in expired[:4]:
        alerts.append(("danger", "x-circle", f"Expired: {batch.product.display_name}, batch {batch.batch_number}, {batch.quantity_on_hand} on hand. Remove from the shelf and write off.", "inventory:batch_adjust", batch.pk))
    for p in out.order_by("brand_name")[:3]:
        alerts.append(("danger", "x-circle", f"Out of stock: {p.display_name}.", "inventory:product_detail", p.pk))
    for batch in expiring[:3]:
        alerts.append(("notice", "clock", f"{batch.product.display_name}, batch {batch.batch_number}, expires {batch.expires_on:%d %b %Y} ({batch.days_to_expiry} days).", "inventory:product_detail", batch.product_id))
    for p in low[:3]:
        alerts.append(("notice", "alert", f"Low stock: {p.display_name}, {p.sellable_qty} left (reorder at {p.reorder_level}).", "inventory:product_detail", p.pk))
    if has_capability(request.user, "purchasing.manage"):
        for d in drafts[:2]:
            alerts.append(("notice", "truck", f"Purchase {d.number} from {d.supplier.name} is waiting to be received.", "purchasing:purchase_detail", d.pk))

    recent = sales.select_related("cashier").prefetch_related("payments")[:8]
    return render(request, "core/dashboard.html", {
        "today": today, "view_all": view_all,
        "today_totals": today_totals, "yesterday_totals": yesterday_totals, "month_totals": month_totals,
        "product_count": product_count, "stock_units": stock_figs["units"], "stock_value": stock_figs["value"],
        "low_count": low.count(), "out_count": out.count(),
        "expiring_count": expiring.count(), "expired_count": expired.count(), "expired_units": expired_figs["units"],
        "expired_value": expired_figs["value"], "alerts": alerts, "recent": recent,
        "has_products": product_count > 0,
    })


def error_404(request, exception=None):
    return render(request, "404.html", status=404)


def error_403(request, exception=None):
    return render(request, "403.html", status=403)


def error_500(request):
    return render(request, "500.html", status=500)
