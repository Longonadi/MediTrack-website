from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from audit.models import AuditLog
from audit.services import record
from core.permissions import has_capability, require_capability
from core.tenancy import get_for_business_or_404

from . import services
from .forms import AdjustBatchForm, ProductForm, ReceiveBatchForm
from .models import Batch, Category, Product, ProductSchedule, StockMovement


def _page(request, qs, per_page=25):
    return Paginator(qs, per_page).get_page(request.GET.get("page"))


@require_capability("inventory.view")
def product_list(request):
    b = request.business
    qs = Product.objects.for_business(b).select_related("schedule", "category")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(brand_name__icontains=q) | Q(generic_name__icontains=q) | Q(barcode=q) | Q(strength__icontains=q))
    category = request.GET.get("category", "")
    if category.isdigit():
        qs = qs.filter(category_id=int(category))
    schedule = request.GET.get("schedule", "")
    if schedule.isdigit():
        qs = qs.filter(schedule_id=int(schedule))
    status = request.GET.get("status", "active")
    if status in ("active", "inactive"):
        qs = qs.filter(status=status)
    qs = services.annotate_stock(qs, request.branch)
    stock = request.GET.get("stock", "")
    if stock == "out":
        qs = qs.filter(sellable_qty__lte=0)
    elif stock == "low":
        qs = qs.filter(sellable_qty__gt=0, sellable_qty__lte=F("reorder_level"))
    elif stock == "ok":
        qs = qs.filter(sellable_qty__gt=F("reorder_level"))
    page = _page(request, qs.order_by("brand_name", "strength"))
    return render(request, "inventory/product_list.html", {
        "page_obj": page, "q": q, "categories": Category.objects.for_business(b),
        "schedules": ProductSchedule.available_to(b), "filters": {"category": category, "schedule": schedule, "status": status, "stock": stock},
        "any_products": Product.objects.for_business(b).exists(),
    })


@require_capability("inventory.manage")
def product_create(request):
    form = ProductForm(request.POST or None, business=request.business)
    if request.method == "POST" and form.is_valid():
        product = form.save()
        record(AuditLog.Action.PRODUCT_CREATED, f"Added product {product.display_name}", request=request, obj=product)
        messages.success(request, f"{product.display_name} added. Receive stock to make it available for sale.")
        return redirect("inventory:product_detail", pk=product.pk)
    return render(request, "inventory/product_form.html", {"form": form, "creating": True})


@require_capability("inventory.manage")
def product_edit(request, pk):
    product = get_for_business_or_404(Product, request.business, pk=pk)
    form = ProductForm(request.POST or None, instance=product, business=request.business)
    if request.method == "POST" and form.is_valid():
        changed = form.changed_data
        form.save()
        record(AuditLog.Action.PRODUCT_CHANGED, f"Changed {product.display_name}: {', '.join(changed) or 'no changes'}",
               request=request, obj=product, data={"changed": changed})
        messages.success(request, f"{product.display_name} saved.")
        return redirect("inventory:product_detail", pk=product.pk)
    return render(request, "inventory/product_form.html", {"form": form, "product": product, "creating": False})


@require_capability("inventory.view")
def product_detail(request, pk):
    b = request.business
    product = get_for_business_or_404(Product.objects.select_related("schedule", "category", "preferred_supplier"), b, pk=pk)
    product_with_stock = services.annotate_stock(Product.objects.filter(pk=product.pk), request.branch).get()
    batches = (Batch.objects.for_business(b).filter(product=product, branch=request.branch)
               .select_related("supplier", "business").order_by("expires_on", "received_on", "id"))
    show_empty = request.GET.get("empty") == "1"
    if not show_empty:
        batches = batches.filter(quantity_on_hand__gt=0)
    movements = (StockMovement.objects.for_business(b).filter(product=product)
                 .select_related("batch", "user")[:15])
    next_batch = services.sellable_batches(b, request.branch, product).first()
    return render(request, "inventory/product_detail.html", {
        "product": product, "stock": product_with_stock, "batches": batches, "movements": movements,
        "next_batch": next_batch, "show_empty": show_empty,
        "allowed": product.schedule.allowed_for(b),
    })


@require_capability("inventory.view")
def batch_list(request):
    b = request.business
    today = timezone.localdate()
    qs = Batch.objects.for_business(b).filter(branch=request.branch).select_related("product", "product__schedule", "supplier", "business")
    state = request.GET.get("state", "")
    if state == "expired":
        qs = qs.filter(expires_on__lte=today, quantity_on_hand__gt=0)
    elif state == "expiring":
        qs = qs.filter(expires_on__gt=today, expires_on__lte=today + timedelta(days=b.expiry_alert_days), quantity_on_hand__gt=0)
    elif state == "empty":
        qs = qs.filter(quantity_on_hand=0)
    else:
        qs = qs.filter(quantity_on_hand__gt=0)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(batch_number__icontains=q) | Q(product__brand_name__icontains=q) | Q(product__generic_name__icontains=q))
    page = _page(request, qs.order_by("expires_on", "product__brand_name"))
    return render(request, "inventory/batch_list.html", {"page_obj": page, "state": state, "q": q})


@require_capability("inventory.manage")
def batch_receive(request):
    initial = {}
    pid = request.GET.get("product", "")
    if pid.isdigit():
        initial["product"] = int(pid)
    form = ReceiveBatchForm(request.POST or None, business=request.business, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            batch = services.receive(
                business=request.business, branch=request.branch, product=d["product"], batch_number=d["batch_number"],
                manufactured_on=d["manufactured_on"], expires_on=d["expires_on"], quantity=d["quantity"],
                unit_cost=d["unit_cost"], supplier=d["supplier"], user=request.user, reference="Direct receipt",
                note=d["note"])
        except services.StockError as exc:
            form.add_error(None, str(exc))
        else:
            record(AuditLog.Action.STOCK_RECEIVED, f"Received {d['quantity']} Ã— {batch.product.display_name}, batch {batch.batch_number}",
                   request=request, obj=batch, data={"quantity": d["quantity"], "unit_cost": str(d["unit_cost"])})
            messages.success(request, f"{d['quantity']} {batch.product.unit} of {batch.product.display_name} received into batch {batch.batch_number}.")
            return redirect("inventory:product_detail", pk=batch.product_id)
    return render(request, "inventory/batch_receive.html", {"form": form})


@require_capability("inventory.adjust")
def batch_adjust(request, pk):
    batch = get_for_business_or_404(Batch.objects.select_related("product", "business"), request.business, pk=pk)
    form = AdjustBatchForm(request.POST or None, batch=batch)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            if d["mode"] == "write_off":
                movement = services.adjust(business=request.business, batch=batch, write_off=d["quantity"], reason=d["reason"], user=request.user)
            else:
                movement = services.adjust(business=request.business, batch=batch, new_quantity=d["quantity"], reason=d["reason"], user=request.user)
        except services.StockError as exc:
            form.add_error(None, str(exc))
        else:
            record(AuditLog.Action.STOCK_ADJUSTED,
                   f"{movement.get_kind_display()} {movement.quantity:+d} on batch {batch.batch_number} of {batch.product.display_name}",
                   request=request, obj=batch, data={"quantity": movement.quantity, "reason": d["reason"]})
            messages.success(request, f"Batch {batch.batch_number} now holds {movement.balance_after}.")
            return redirect("inventory:product_detail", pk=batch.product_id)
    return render(request, "inventory/batch_adjust.html", {"form": form, "batch": batch})


@require_capability("inventory.manage")
def movement_list(request):
    b = request.business
    qs = StockMovement.objects.for_business(b).select_related("product", "batch", "user")
    kind = request.GET.get("kind", "")
    if kind in StockMovement.Kind.values:
        qs = qs.filter(kind=kind)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(product__brand_name__icontains=q) | Q(batch__batch_number__icontains=q) | Q(reference__icontains=q))
    page = _page(request, qs, 40)
    return render(request, "inventory/movement_list.html", {"page_obj": page, "kind": kind, "q": q, "kinds": StockMovement.Kind.choices})


@require_capability("pos.sell")
def product_search_api(request):
    """JSON search used by the POS. Returns sellable stock per product for the user's branch."""
    b = request.business
    q = request.GET.get("q", "").strip()
    qs = Product.objects.for_business(b).filter(status=Product.Status.ACTIVE).select_related("schedule")
    exact = None
    if q:
        exact = qs.filter(barcode=q).first()
        qs = qs.filter(Q(brand_name__icontains=q) | Q(generic_name__icontains=q) | Q(barcode=q))
    qs = services.annotate_stock(qs, request.branch).order_by("brand_name", "strength")[:20]
    today = timezone.localdate()
    results = []
    for p in qs:
        nxt = services.sellable_batches(b, request.branch, p, today).first()
        results.append({
            "id": p.id, "name": p.display_name, "generic": p.generic_name, "unit": p.unit,
            "price": str(p.selling_price), "stock": p.sellable_qty, "expired": p.expired_qty,
            "barcode": p.barcode, "schedule": p.schedule.name,
            "rx": p.schedule.requires_prescription, "pharmacist": p.schedule.requires_pharmacist,
            "allowed": p.schedule.allowed_for(b),
            "next_expiry": nxt.expires_on.strftime("%d %b %Y") if nxt else None,
            "next_batch": nxt.batch_number if nxt else None,
        })
    return JsonResponse({"results": results, "exact_id": exact.id if exact else None})
