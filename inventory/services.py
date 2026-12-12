"""All stock changes go through this module.

Rules enforced here (and backed by database constraints):
- a batch is sellable only if it has not expired (expires_on > today) and has stock;
- stock never goes negative;
- every change writes a StockMovement with the resulting batch balance;
- allocation is FEFO: earliest expiry first, then earliest received, then lowest id.
"""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Batch, Product, StockMovement


class StockError(Exception):
    """A stock rule would be broken. The message is safe to show to staff."""


@dataclass
class Allocation:
    batch: Batch
    quantity: int


def today():
    return timezone.localdate()


def sellable_batches(business, branch, product=None, on=None):
    on = on or today()
    qs = Batch.objects.for_business(business).filter(branch=branch, expires_on__gt=on, quantity_on_hand__gt=0)
    if product is not None:
        qs = qs.filter(product=product)
    return qs.order_by("expires_on", "received_on", "id")


def annotate_stock(products, branch, on=None):
    """Add sellable_qty and expired_qty to a Product queryset for one branch."""
    on = on or today()
    in_branch = Q(batches__branch=branch)
    return products.annotate(
        sellable_qty=Coalesce(Sum("batches__quantity_on_hand", filter=in_branch & Q(batches__expires_on__gt=on)), Value(0)),
        expired_qty=Coalesce(Sum("batches__quantity_on_hand", filter=in_branch & Q(batches__expires_on__lte=on)), Value(0)),
    )


def stock_state(product, alert_days=None):
    qty = getattr(product, "sellable_qty", 0)
    if qty <= 0:
        return "out"
    if qty <= product.reorder_level:
        return "low"
    return "ok"


def expiring_batches(business, branch, on=None):
    on = on or today()
    limit = on + timedelta(days=business.expiry_alert_days)
    return Batch.objects.for_business(business).filter(
        branch=branch, quantity_on_hand__gt=0, expires_on__gt=on, expires_on__lte=limit)


def expired_batches(business, branch, on=None):
    on = on or today()
    return Batch.objects.for_business(business).filter(branch=branch, quantity_on_hand__gt=0, expires_on__lte=on)


def _move(batch, delta, kind, *, user, reference="", note=""):
    """Apply a signed quantity change to a locked batch and log it."""
    new_balance = batch.quantity_on_hand + delta
    if new_balance < 0:
        raise StockError(f"Batch {batch.batch_number} has only {batch.quantity_on_hand} in stock.")
    batch.quantity_on_hand = new_balance
    batch.save(update_fields=["quantity_on_hand", "updated_at"])
    return StockMovement.objects.create(
        business=batch.business, product=batch.product, batch=batch, branch=batch.branch, user=user,
        kind=kind, quantity=delta, balance_after=new_balance, reference=reference[:60], note=note[:300])


def check_product_allowed(business, product):
    if product.business_id != business.id:
        raise StockError("That product does not belong to this business.")
    if not product.schedule.allowed_for(business):
        raise StockError(
            f"{product.display_name} is in the “{product.schedule.name}” schedule, which is not permitted for a "
            f"{business.get_business_type_display().lower()}.")


@transaction.atomic
def receive(*, business, branch, product, batch_number, expires_on, quantity, unit_cost, user,
            manufactured_on=None, supplier=None, purchase_line=None, reference="", note=""):
    check_product_allowed(business, product)
    if branch.business_id != business.id:
        raise StockError("That branch does not belong to this business.")
    batch_number = (batch_number or "").strip()
    if not batch_number:
        raise StockError("Enter the batch number printed on the pack.")
    if quantity is None or int(quantity) < 1:
        raise StockError("Quantity received must be at least 1.")
    if expires_on <= today():
        raise StockError(f"Batch {batch_number} has already expired ({expires_on:%d %b %Y}) and cannot be received.")
    if manufactured_on and manufactured_on >= expires_on:
        raise StockError("The manufacturing date must be before the expiry date.")
    if manufactured_on and manufactured_on > today():
        raise StockError("The manufacturing date cannot be in the future.")

    batch = (Batch.objects.select_for_update()
             .filter(business=business, product=product, branch=branch, batch_number=batch_number, expires_on=expires_on)
             .first())
    if batch is None:
        batch = Batch.objects.create(
            business=business, product=product, branch=branch, supplier=supplier, purchase_line=purchase_line,
            batch_number=batch_number, manufactured_on=manufactured_on, expires_on=expires_on,
            quantity_received=0, quantity_on_hand=0, unit_cost=unit_cost)
    else:
        # Weighted average cost when topping up an existing batch.
        existing_value = batch.unit_cost * batch.quantity_on_hand
        total_qty = batch.quantity_on_hand + int(quantity)
        batch.unit_cost = ((existing_value + unit_cost * int(quantity)) / total_qty).quantize(Decimal("0.01"))
    batch.quantity_received += int(quantity)
    batch.save()
    _move(batch, int(quantity), StockMovement.Kind.RECEIPT, user=user, reference=reference, note=note)
    return batch


def allocate_fefo(business, branch, product, quantity, on=None):
    """Lock and pick batches for `quantity` units. Must run inside transaction.atomic().

    Raises StockError if the sellable (non-expired) stock is not enough. Nothing is changed here.
    """
    if quantity < 1:
        raise StockError("Quantity must be at least 1.")
    batches = list(sellable_batches(business, branch, product, on).select_for_update())
    available = sum(b.quantity_on_hand for b in batches)
    if available < quantity:
        if available == 0:
            raise StockError(f"{product.display_name} is out of sellable stock.")
        raise StockError(f"Only {available} {product.unit} of {product.display_name} in sellable stock; {quantity} requested.")
    picks, remaining = [], quantity
    for batch in batches:
        if remaining == 0:
            break
        take = min(batch.quantity_on_hand, remaining)
        picks.append(Allocation(batch, take))
        remaining -= take
    return picks


def issue(allocations, *, user, reference, kind=StockMovement.Kind.SALE):
    for alloc in allocations:
        _move(alloc.batch, -alloc.quantity, kind, user=user, reference=reference)


@transaction.atomic
def adjust(*, business, batch, new_quantity=None, write_off=None, reason, user):
    """Set a counted quantity, or write off a number of units. Reason is required."""
    reason = (reason or "").strip()
    if not reason:
        raise StockError("Give a reason for the adjustment.")
    batch = Batch.objects.select_for_update().get(pk=batch.pk, business=business)
    if write_off is not None:
        if write_off < 1:
            raise StockError("Write off at least 1 unit.")
        return _move(batch, -write_off, StockMovement.Kind.WRITE_OFF, user=user, reference="Write-off", note=reason)
    if new_quantity is None or new_quantity < 0:
        raise StockError("Counted quantity cannot be negative.")
    delta = new_quantity - batch.quantity_on_hand
    if delta == 0:
        raise StockError("The counted quantity matches the system quantity; nothing to adjust.")
    if delta > 0 and batch.is_expired():
        raise StockError("Stock cannot be added to an expired batch.")
    return _move(batch, delta, StockMovement.Kind.ADJUSTMENT, user=user, reference="Stock count", note=reason)


def restock_from_return(batch, quantity, *, user, reference, note):
    batch = Batch.objects.select_for_update().get(pk=batch.pk)
    return _move(batch, quantity, StockMovement.Kind.RETURN, user=user, reference=reference, note=note)


def log_unrestocked_return(batch, quantity, *, user, reference, note):
    """Record returned units that were not put back on the shelf (no stock change)."""
    return StockMovement.objects.create(
        business=batch.business, product=batch.product, batch=batch, branch=batch.branch, user=user,
        kind=StockMovement.Kind.WRITE_OFF, quantity=0, balance_after=batch.quantity_on_hand,
        reference=reference[:60], note=f"{quantity} returned unit(s) not restocked. {note}"[:300])
