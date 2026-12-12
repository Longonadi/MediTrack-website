import json
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from audit.models import AuditLog
from audit.services import client_ip, record
from core.permissions import has_capability, require_capability
from core.tenancy import get_for_business_or_404

from .models import Payment, Sale
from .services import SaleError, SaleRequest, complete_sale, process_return


@require_capability("pos.sell")
def pos(request):
    return render(request, "sales/pos.html", {
        "payment_methods": Payment.Method.choices,
        "max_discount": request.user.max_discount_percent(),
        "can_supervise": request.user.can_supervise_rx,
        "is_ppmv": request.business.is_ppmv,
    })


@require_POST
@require_capability("pos.sell")
def pos_complete(request):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "errors": ["The sale could not be read. Reload the page and try again."]}, status=400)
    req = SaleRequest(
        items=data.get("items") or [],
        payments=data.get("payments") or [],
        discount=data.get("discount") or "0",
        customer_name=str(data.get("customer_name") or ""),
        customer_phone=str(data.get("customer_phone") or ""),
        prescription=data.get("prescription") or None,
        supervisor_email=str(data.get("supervisor_email") or ""),
        supervisor_password=str(data.get("supervisor_password") or ""),
        client_uuid=str(data.get("client_uuid") or ""),
    )
    try:
        sale = complete_sale(business=request.business, branch=request.branch, cashier=request.user, req=req,
                             ip=client_ip(request), request=request)
    except SaleError as exc:
        record(AuditLog.Action.SALE_REFUSED, f"Sale refused: {exc.errors[0]}"[:300], request=request,
               data={"errors": exc.errors})
        return JsonResponse({"ok": False, "errors": exc.errors}, status=422)
    return JsonResponse({"ok": True, "sale_id": sale.pk, "number": sale.number,
                         "receipt_url": reverse("sales:receipt", args=[sale.pk]),
                         "total": str(sale.total), "change": str(sale.change_given)})


def _sales_for(request):
    qs = Sale.objects.for_business(request.business)
    if not has_capability(request.user, "sales.view_all"):
        qs = qs.filter(cashier=request.user)
    return qs


@require_capability("pos.sell")
def sale_list(request):
    qs = _sales_for(request).select_related("cashier").prefetch_related("payments")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(customer_name__icontains=q) | Q(customer_phone__icontains=q))
    period = request.GET.get("period", "")
    today = timezone.localdate()
    if period == "today":
        qs = qs.filter(created_at__date=today)
    elif period == "week":
        qs = qs.filter(created_at__date__gte=today - timedelta(days=6))
    elif period == "month":
        qs = qs.filter(created_at__date__gte=today.replace(day=1))
    cashier = request.GET.get("cashier", "")
    if cashier.isdigit() and has_capability(request.user, "sales.view_all"):
        qs = qs.filter(cashier_id=int(cashier))
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    cashiers = User.objects.filter(business=request.business) if has_capability(request.user, "sales.view_all") else None
    return render(request, "sales/sale_list.html", {"page_obj": page, "q": q, "period": period, "cashier": cashier, "cashiers": cashiers})


@require_capability("pos.sell")
def sale_detail(request, pk):
    sale = get_for_business_or_404(_sales_for(request).select_related("cashier", "supervising_pharmacist", "prescription", "branch"),
                                   request.business, pk=pk)
    lines = sale.lines.prefetch_related("allocations__batch", "return_lines")
    return render(request, "sales/sale_detail.html", {
        "sale": sale, "lines": lines, "payments": sale.payments.all(),
        "returns": sale.returns.select_related("processed_by").prefetch_related("lines__sale_line"),
        "can_return": has_capability(request.user, "sales.return") and sale.status != Sale.Status.RETURNED,
    })


@require_capability("pos.sell")
def receipt(request, pk):
    sale = get_for_business_or_404(_sales_for(request).select_related("cashier", "supervising_pharmacist", "branch"), request.business, pk=pk)
    return render(request, "sales/receipt.html", {"sale": sale, "lines": sale.lines.all(), "payments": sale.payments.all()})


@require_capability("sales.return")
def return_create(request, pk):
    sale = get_for_business_or_404(Sale, request.business, pk=pk)
    lines = list(sale.lines.select_related("product"))
    for line in lines:
        line.posted_qty = request.POST.get(f"qty_{line.id}", "")
        line.posted_restock = request.POST.get(f"restock_{line.id}") == "on"
    errors = []
    if request.method == "POST":
        items = []
        for line in lines:
            items.append({
                "sale_line_id": line.id,
                "quantity": request.POST.get(f"qty_{line.id}") or 0,
                "restock": request.POST.get(f"restock_{line.id}") == "on",
            })
        try:
            sale_return = process_return(business=request.business, sale=sale, user=request.user, lines=items,
                                         reason=request.POST.get("reason", ""), refund_method=request.POST.get("refund_method", ""),
                                         request=request)
        except SaleError as exc:
            errors = exc.errors
        else:
            messages.success(request, f"Return {sale_return.number} recorded. Refund {request.business.currency_symbol}{sale_return.refund_amount:,.2f} "
                                      f"by {sale_return.get_refund_method_display().lower()}.")
            return redirect("sales:sale_detail", pk=sale.pk)
    return render(request, "sales/return_form.html", {
        "sale": sale, "lines": lines, "errors": errors, "methods": Payment.Method.choices, "post": request.POST})
