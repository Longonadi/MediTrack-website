"""Sale and return transactions. Everything is validated here, on the server.

The browser only sends product ids, quantities, the discount, payments and prescription details.
Prices, costs, stock and permissions always come from the database.
"""
import uuid as uuid_lib
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from accounts import throttle
from accounts.models import User
from audit.models import AuditLog
from audit.services import record
from inventory import services as stock
from inventory.models import Product

from .models import Payment, Prescription, ReturnLine, Sale, SaleAllocation, SaleLine, SaleReturn

CENT = Decimal("0.01")


class SaleError(Exception):
    """The sale cannot be completed. `errors` is a list of messages safe to show to staff."""

    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__("; ".join(self.errors))


def money(value, name="amount"):
    try:
        amount = Decimal(str(value if value not in (None, "") else "0")).quantize(CENT)
    except (InvalidOperation, ValueError):
        raise SaleError(f"Enter a valid {name}.")
    if amount < 0:
        raise SaleError(f"The {name} cannot be negative.")
    return amount


@dataclass
class SaleRequest:
    items: list                       # [{"product_id": int, "quantity": int}]
    payments: list                    # [{"method": str, "amount": str, "reference": str}]
    discount: str = "0"
    customer_name: str = ""
    customer_phone: str = ""
    prescription: dict | None = None  # patient_name, prescriber_name, prescriber_reg_no, facility, issued_on, notes
    supervisor_email: str = ""
    supervisor_password: str = ""
    client_uuid: str = ""
    extra: dict = field(default_factory=dict)


def _parse_items(business, raw_items):
    if not raw_items:
        raise SaleError("Add at least one product to the sale.")
    merged = OrderedDict()
    for item in raw_items:
        try:
            pid = int(item.get("product_id"))
            qty = int(item.get("quantity"))
        except (TypeError, ValueError):
            raise SaleError("Each line needs a product and a whole-number quantity.")
        if qty < 1:
            raise SaleError("Quantities must be at least 1.")
        if qty > 100000:
            raise SaleError("That quantity is too large for one sale line.")
        merged[pid] = merged.get(pid, 0) + qty
    products = {p.id: p for p in Product.objects.for_business(business).select_related("schedule").filter(id__in=merged)}
    lines = []
    for pid, qty in merged.items():
        product = products.get(pid)
        if product is None:
            raise SaleError("One of the products is not in this business's catalogue.")
        lines.append((product, qty))
    return lines


def _parse_prescription(data):
    data = data or {}
    required = {
        "patient_name": "patient name",
        "prescriber_name": "prescriber name",
        "prescriber_reg_no": "prescriber registration number",
        "issued_on": "prescription date",
    }
    missing = [label for key, label in required.items() if not str(data.get(key, "")).strip()]
    if missing:
        raise SaleError("Prescription details are missing: " + ", ".join(missing) + ".")
    try:
        issued = data["issued_on"] if isinstance(data["issued_on"], date) else date.fromisoformat(str(data["issued_on"]))
    except ValueError:
        raise SaleError("Enter the prescription date as a valid date.")
    if issued > timezone.localdate():
        raise SaleError("The prescription date cannot be in the future.")
    return {
        "patient_name": str(data["patient_name"]).strip()[:160],
        "prescriber_name": str(data["prescriber_name"]).strip()[:160],
        "prescriber_reg_no": str(data["prescriber_reg_no"]).strip()[:80],
        "facility": str(data.get("facility", "")).strip()[:160],
        "issued_on": issued,
        "notes": str(data.get("notes", "")).strip()[:300],
    }


def _resolve_supervisor(business, cashier, req, ip):
    """Return the registered pharmacist overseeing this sale, or raise SaleError."""
    if cashier.can_supervise_rx:
        return cashier
    email = (req.supervisor_email or "").strip().lower()
    if not email or not req.supervisor_password:
        raise SaleError("A registered pharmacist must approve this sale. Ask them to enter their email and password.")
    if throttle.is_locked("rx-approval", email, ip):
        raise SaleError(f"Too many failed approval attempts. Try again in {throttle.lockout_minutes()} minutes.")
    pharmacist = User.objects.filter(email=email, business=business, is_active=True).first()
    if pharmacist is None or not pharmacist.check_password(req.supervisor_password) or not pharmacist.can_supervise_rx:
        throttle.register_failure("rx-approval", email, ip)
        raise SaleError("Pharmacist approval failed. Check the email and password of a registered pharmacist in this business.")
    throttle.reset("rx-approval", email, ip)
    return pharmacist


def _parse_payments(raw, total):
    methods = dict(Payment.Method.choices)
    payments = []
    for p in raw or []:
        amount = money(p.get("amount"), "payment amount")
        if amount == 0:
            continue
        method = p.get("method")
        if method not in methods:
            raise SaleError("Choose a payment method.")
        payments.append({"method": method, "amount": amount, "reference": str(p.get("reference", "")).strip()[:80]})
    paid = sum((p["amount"] for p in payments), Decimal("0"))
    if total > 0 and not payments:
        raise SaleError("Record the payment before completing the sale.")
    if paid < total:
        raise SaleError(f"Payment is short by {total - paid:,.2f}.")
    change = paid - total
    cash = sum((p["amount"] for p in payments if p["method"] == Payment.Method.CASH), Decimal("0"))
    if change > cash:
        raise SaleError("Only cash payments can be more than the total. Reduce the transfer or card amount.")
    return payments, paid, change


def complete_sale(*, business, branch, cashier, req: SaleRequest, ip=None, request=None):
    if branch is None or branch.business_id != business.id:
        raise SaleError("No branch is set up for this account.")

    # Idempotency: a repeated submission with the same client uuid returns the first sale.
    sale_uuid = None
    if req.client_uuid:
        try:
            sale_uuid = uuid_lib.UUID(str(req.client_uuid))
        except ValueError:
            raise SaleError("Invalid sale reference.")
        existing = Sale.objects.filter(business=business, uuid=sale_uuid).first()
        if existing is not None:
            return existing

    lines = _parse_items(business, req.items)
    errors = []
    for product, _qty in lines:
        if not product.is_active:
            errors.append(f"{product.display_name} is marked inactive and cannot be sold.")
        elif not product.schedule.allowed_for(business):
            errors.append(f"{product.display_name} ({product.schedule.name}) is not permitted for a "
                          f"{business.get_business_type_display().lower()}.")
    if errors:
        raise SaleError(errors)

    needs_rx = any(p.schedule.requires_prescription for p, _ in lines)
    needs_pharmacist = needs_rx or any(p.schedule.requires_pharmacist for p, _ in lines)
    prescription_data = _parse_prescription(req.prescription) if needs_rx else None
    supervisor = _resolve_supervisor(business, cashier, req, ip) if needs_pharmacist else None

    subtotal = sum((p.selling_price * q for p, q in lines), Decimal("0")).quantize(CENT)
    discount = money(req.discount, "discount")
    if discount > subtotal:
        raise SaleError("The discount cannot be more than the subtotal.")
    if discount > 0:
        percent = discount / subtotal * 100 if subtotal else Decimal("100")
        limit = cashier.max_discount_percent()
        if percent > limit:
            raise SaleError(f"Your role can give at most {limit:.0f}% discount on a sale "
                            f"({subtotal * limit / 100:,.2f} on this one).")
    total = subtotal - discount
    payments, paid, change = _parse_payments(req.payments, total)

    with transaction.atomic():
        # Allocate first so a stock problem stops the sale before anything is written.
        allocations = []
        stock_errors = []
        for product, qty in lines:
            try:
                allocations.append(stock.allocate_fefo(business, branch, product, qty))
            except stock.StockError as exc:
                stock_errors.append(str(exc))
        if stock_errors:
            raise SaleError(stock_errors)

        prescription = None
        if prescription_data:
            prescription = Prescription.objects.create(
                business=business, recorded_by=cashier, verified_by=supervisor, **prescription_data)

        number = business.next_number("sale_sequence", "S")
        sale = Sale.objects.create(
            business=business, branch=branch, cashier=cashier, supervising_pharmacist=supervisor,
            prescription=prescription, number=number, uuid=sale_uuid or uuid_lib.uuid4(),
            customer_name=req.customer_name.strip()[:160], customer_phone=req.customer_phone.strip()[:40],
            subtotal=subtotal, discount=discount, total=total, amount_paid=paid, change_given=change)

        remaining_discount = discount
        cost_total = Decimal("0")
        for index, ((product, qty), picks) in enumerate(zip(lines, allocations)):
            gross = (product.selling_price * qty).quantize(CENT)
            if index == len(lines) - 1:
                line_discount = remaining_discount
            else:
                line_discount = (discount * gross / subtotal).quantize(CENT) if subtotal else Decimal("0")
                remaining_discount -= line_discount
            line_cost = sum((a.batch.unit_cost * a.quantity for a in picks), Decimal("0")).quantize(CENT)
            line = SaleLine.objects.create(
                sale=sale, product=product, product_name=product.display_name[:260], quantity=qty,
                unit_price=product.selling_price, discount=line_discount, line_total=gross - line_discount,
                cost_total=line_cost, requires_prescription=product.schedule.requires_prescription)
            SaleAllocation.objects.bulk_create(
                [SaleAllocation(line=line, batch=a.batch, quantity=a.quantity, unit_cost=a.batch.unit_cost) for a in picks])
            stock.issue(picks, user=cashier, reference=number)
            cost_total += line_cost

        sale.cost_total = cost_total
        sale.save(update_fields=["cost_total"])
        Payment.objects.bulk_create([Payment(sale=sale, **p) for p in payments])

        record(AuditLog.Action.SALE_COMPLETED, f"Sale {number} for {total:,.2f}", request=request,
               business=business, user=cashier, obj=sale,
               data={"lines": len(lines), "discount": str(discount),
                     "supervisor": supervisor.email if supervisor else None, "prescription": bool(prescription)})
    return sale


def process_return(*, business, sale, user, lines, reason, refund_method, request=None):
    """lines: [{"sale_line_id": int, "quantity": int, "restock": bool}]"""
    reason = (reason or "").strip()
    if not reason:
        raise SaleError("Give a reason for the return.")
    if refund_method not in dict(Payment.Method.choices):
        raise SaleError("Choose how the refund is paid.")
    if sale.business_id != business.id:
        raise SaleError("That sale does not belong to this business.")

    wanted = []
    for item in lines:
        try:
            qty = int(item.get("quantity") or 0)
            line_id = int(item.get("sale_line_id"))
        except (TypeError, ValueError):
            raise SaleError("Enter whole-number quantities to return.")
        if qty < 0:
            raise SaleError("Quantities cannot be negative.")
        if qty:
            wanted.append((line_id, qty, bool(item.get("restock"))))
    if not wanted:
        raise SaleError("Enter a quantity for at least one item to return.")

    with transaction.atomic():
        sale = Sale.objects.select_for_update().get(pk=sale.pk, business=business)
        sale_lines = {l.id: l for l in sale.lines.select_related("product")}
        number = None
        plan = []
        for line_id, qty, restock in wanted:
            line = sale_lines.get(line_id)
            if line is None:
                raise SaleError("One of the items is not part of this sale.")
            if qty > line.returnable_quantity:
                raise SaleError(f"Only {line.returnable_quantity} of {line.product_name} can still be returned.")
            plan.append((line, qty, restock))

        number = business.next_number("return_sequence", "R")
        sale_return = SaleReturn.objects.create(
            business=business, number=number, sale=sale, processed_by=user, reason=reason[:300],
            refund_amount=Decimal("0"), refund_method=refund_method)
        refund_total = Decimal("0")
        for line, qty, restock in plan:
            already_refunded = sum((rl.amount for rl in line.return_lines.all()), Decimal("0"))
            if qty == line.returnable_quantity:
                amount = line.line_total - already_refunded
            else:
                amount = (line.line_total * qty / line.quantity).quantize(CENT)
            restocked = 0
            cost_amount = Decimal("0")
            remaining = qty
            for alloc in line.allocations.select_for_update().select_related("batch"):
                free = alloc.quantity - alloc.returned_quantity
                if free <= 0 or remaining == 0:
                    continue
                take = min(free, remaining)
                alloc.returned_quantity += take
                alloc.save(update_fields=["returned_quantity"])
                cost_amount += alloc.unit_cost * take
                if restock and not alloc.batch.is_expired():
                    stock.restock_from_return(alloc.batch, take, user=user, reference=number, note=reason)
                    restocked += take
                else:
                    stock.log_unrestocked_return(alloc.batch, take, user=user, reference=number, note=reason)
                remaining -= take
            ReturnLine.objects.create(sale_return=sale_return, sale_line=line, quantity=qty,
                                      restocked_quantity=restocked, amount=amount, cost_amount=cost_amount)
            refund_total += amount

        sale_return.refund_amount = refund_total
        sale_return.save(update_fields=["refund_amount"])
        all_returned = all(l.returnable_quantity == 0 for l in sale.lines.all())
        sale.status = Sale.Status.RETURNED if all_returned else Sale.Status.PARTLY_RETURNED
        sale.save(update_fields=["status", "updated_at"])
        record(AuditLog.Action.RETURN_PROCESSED, f"Return {number} on sale {sale.number}: refund {refund_total:,.2f}",
               request=request, business=business, user=user, obj=sale_return,
               data={"reason": reason, "lines": [[l.id, q, r] for l, q, r in plan]})
    return sale_return
