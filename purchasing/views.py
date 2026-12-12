from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit.models import AuditLog
from audit.services import record
from core.permissions import require_capability
from core.tenancy import get_for_business_or_404
from inventory import services as stock

from .forms import LineFormSet, PurchaseForm, SupplierForm
from .models import Purchase, PurchaseLine, Supplier

LINE_VALUE = ExpressionWrapper(F("lines__quantity") * F("lines__unit_cost"), output_field=DecimalField(max_digits=14, decimal_places=2))


@require_capability("purchasing.manage")
def supplier_list(request):
    b = request.business
    qs = Supplier.objects.for_business(b).annotate(
        purchase_count=Count("purchases", filter=Q(purchases__status=Purchase.Status.RECEIVED), distinct=True))
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(contact_person__icontains=q) | Q(phone__icontains=q))
    show = request.GET.get("show", "active")
    if show == "active":
        qs = qs.filter(is_active=True)
    return render(request, "purchasing/supplier_list.html", {
        "suppliers": qs.order_by("name"), "q": q, "show": show, "any": Supplier.objects.for_business(b).exists()})


@require_capability("purchasing.manage")
def supplier_form(request, pk=None):
    supplier = get_for_business_or_404(Supplier, request.business, pk=pk) if pk else None
    form = SupplierForm(request.POST or None, instance=supplier, business=request.business)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        record(AuditLog.Action.SUPPLIER_CHANGED, f"Saved supplier {obj.name}", request=request, obj=obj)
        messages.success(request, f"{obj.name} saved.")
        return redirect("purchasing:supplier_detail", pk=obj.pk)
    return render(request, "purchasing/supplier_form.html", {"form": form, "supplier": supplier})


@require_capability("purchasing.manage")
def supplier_detail(request, pk):
    supplier = get_for_business_or_404(Supplier, request.business, pk=pk)
    purchases = supplier.purchases.annotate(value=Sum(LINE_VALUE)).order_by("-ordered_on", "-id")
    received = purchases.filter(status=Purchase.Status.RECEIVED)
    total = sum((p.value or 0 for p in received), 0)
    return render(request, "purchasing/supplier_detail.html", {
        "supplier": supplier, "purchases": purchases[:50], "received_total": total, "received_count": received.count()})


@require_capability("purchasing.manage")
def purchase_list(request):
    b = request.business
    qs = Purchase.objects.for_business(b).select_related("supplier").annotate(value=Sum(LINE_VALUE), line_count=Count("lines"))
    status = request.GET.get("status", "")
    if status in Purchase.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(invoice_ref__icontains=q) | Q(supplier__name__icontains=q))
    page = Paginator(qs.order_by("-ordered_on", "-id"), 25).get_page(request.GET.get("page"))
    return render(request, "purchasing/purchase_list.html", {
        "page_obj": page, "status": status, "q": q, "statuses": Purchase.Status.choices,
        "any": Purchase.objects.for_business(b).exists(), "has_suppliers": Supplier.objects.for_business(b).exists()})


def _save_purchase(request, purchase=None):
    b = request.business
    initial = {"supplier": request.GET.get("supplier")} if purchase is None and request.GET.get("supplier", "").isdigit() else None
    form = PurchaseForm(request.POST or None, instance=purchase, business=b, initial=initial)
    formset = LineFormSet(request.POST or None, instance=purchase or Purchase(business=b), business=b, prefix="lines")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        receive_now = request.POST.get("action") == "receive"
        try:
            with transaction.atomic():
                obj = form.save(commit=False)
                if obj.pk is None:
                    obj.business = b
                    obj.branch = request.branch
                    obj.created_by = request.user
                    obj.number = b.next_number("purchase_sequence", "P")
                obj.save()
                formset.instance = obj
                formset.save()
                record(AuditLog.Action.PURCHASE_SAVED, f"Saved purchase {obj.number} from {obj.supplier.name}", request=request, obj=obj)
                if receive_now:
                    _receive(request, obj)
        except stock.StockError as exc:
            # The transaction rolled back: forget ids assigned in memory so a resubmission inserts afresh.
            if purchase is None:
                form.instance.pk = None
                form.instance.number = ""
                for f in formset.forms:
                    f.instance.pk = None
            form.add_error(None, f"Nothing was saved. {exc}")
        else:
            if receive_now:
                messages.success(request, f"Purchase {obj.number} received. Stock is now available for sale.")
            else:
                messages.success(request, f"Purchase {obj.number} saved as a draft. Receive it when the goods are checked.")
            return redirect("purchasing:purchase_detail", pk=obj.pk)
    return render(request, "purchasing/purchase_form.html", {"form": form, "formset": formset, "purchase": purchase})


def _receive(request, purchase):
    """Receive every line of a draft purchase into batches. Caller wraps in a transaction."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk, business=request.business)
    if purchase.status != Purchase.Status.DRAFT:
        raise stock.StockError("Only draft purchases can be received.")
    lines = list(purchase.lines.select_related("product", "product__schedule"))
    if not lines:
        raise stock.StockError("This purchase has no lines to receive.")
    for line in lines:
        stock.receive(
            business=request.business, branch=purchase.branch, product=line.product, batch_number=line.batch_number,
            manufactured_on=line.manufactured_on, expires_on=line.expires_on, quantity=line.quantity,
            unit_cost=line.unit_cost, supplier=purchase.supplier, purchase_line=line, user=request.user,
            reference=purchase.number)
        if line.product.purchase_price != line.unit_cost:
            line.product.purchase_price = line.unit_cost
            line.product.save(update_fields=["purchase_price", "updated_at"])
    purchase.status = Purchase.Status.RECEIVED
    purchase.received_on = timezone.localdate()
    purchase.received_by = request.user
    purchase.save(update_fields=["status", "received_on", "received_by", "updated_at"])
    record(AuditLog.Action.STOCK_RECEIVED, f"Received purchase {purchase.number}: {len(lines)} line(s)", request=request, obj=purchase)


@require_capability("purchasing.manage")
def purchase_create(request):
    if not Supplier.objects.for_business(request.business).filter(is_active=True).exists():
        messages.info(request, "Add a supplier first. Every purchase is recorded against a supplier.")
        return redirect("purchasing:supplier_create")
    return _save_purchase(request)


@require_capability("purchasing.manage")
def purchase_edit(request, pk):
    purchase = get_for_business_or_404(Purchase, request.business, pk=pk)
    if purchase.status != Purchase.Status.DRAFT:
        messages.error(request, "Received or cancelled purchases cannot be changed. Use a stock adjustment to correct stock.")
        return redirect("purchasing:purchase_detail", pk=pk)
    return _save_purchase(request, purchase)


@require_capability("purchasing.manage")
def purchase_detail(request, pk):
    purchase = get_for_business_or_404(Purchase.objects.select_related("supplier", "created_by", "received_by", "branch"), request.business, pk=pk)
    lines = purchase.lines.select_related("product")
    return render(request, "purchasing/purchase_detail.html", {"purchase": purchase, "lines": lines})


@require_POST
@require_capability("purchasing.manage")
def purchase_receive(request, pk):
    purchase = get_for_business_or_404(Purchase, request.business, pk=pk)
    try:
        with transaction.atomic():
            _receive(request, purchase)
    except stock.StockError as exc:
        messages.error(request, f"Nothing was received. {exc}")
    else:
        messages.success(request, f"Purchase {purchase.number} received. Stock is now available for sale.")
    return redirect("purchasing:purchase_detail", pk=pk)


@require_POST
@require_capability("purchasing.manage")
def purchase_cancel(request, pk):
    purchase = get_for_business_or_404(Purchase, request.business, pk=pk)
    if purchase.status != Purchase.Status.DRAFT:
        messages.error(request, "Only draft purchases can be cancelled.")
    else:
        purchase.status = Purchase.Status.CANCELLED
        purchase.save(update_fields=["status", "updated_at"])
        record(AuditLog.Action.PURCHASE_CANCELLED, f"Cancelled purchase {purchase.number}", request=request, obj=purchase)
        messages.success(request, f"Purchase {purchase.number} cancelled. No stock was changed.")
    return redirect("purchasing:purchase_detail", pk=pk)
