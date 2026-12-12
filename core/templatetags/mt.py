from decimal import Decimal, InvalidOperation

from django import template
from django.forms import CheckboxInput, RadioSelect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag
def icon(name, size=""):
    cls = "icon icon--s" if size == "s" else "icon"
    return format_html('<svg class="{}" aria-hidden="true" focusable="false"><use href="#i-{}"></use></svg>', cls, name)


@register.simple_tag(takes_context=True)
def navlink(context, url_name, label, icon_name, prefix=None):
    request = context.get("request")
    current = ""
    view_name = getattr(getattr(request, "resolver_match", None), "view_name", "") or ""
    if view_name == url_name or (prefix and view_name.startswith(prefix)):
        current = ' aria-current="page"'
    return format_html('<a href="{}"{}>{}<span>{}</span></a>', reverse(url_name), mark_safe(current), icon(icon_name), label)


@register.filter
def amount(value):
    try:
        return f"{Decimal(value):,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return value


@register.simple_tag(takes_context=True)
def money(context, value):
    business = context.get("business")
    symbol = business.currency_symbol if business else "₦"
    return f"{symbol}{amount(value)}"


@register.inclusion_tag("includes/field.html")
def field(bound, optional=False, help_text=None, extra_class=""):
    describedby = []
    if bound.help_text or help_text:
        describedby.append(f"{bound.auto_id}-help")
    if bound.errors:
        describedby.append(f"{bound.auto_id}-error")
    attrs = {}
    if describedby:
        attrs["aria-describedby"] = " ".join(describedby)
    if bound.errors:
        attrs["aria-invalid"] = "true"
    widget = bound.field.widget
    return {
        "f": bound,
        "widget_html": bound.as_widget(attrs=attrs),
        "is_check": isinstance(widget, CheckboxInput),
        "is_radio": isinstance(widget, RadioSelect),
        "optional": optional or (not bound.field.required and not isinstance(widget, CheckboxInput)),
        "help": help_text or bound.help_text,
        "extra_class": extra_class,
    }


EXPIRY_LABELS = {
    "expired": ("expired", "x-circle", "Expired"),
    "expiring": ("expiring", "clock", "Expiring"),
    "ok": ("ok", "check", "In date"),
}


@register.simple_tag
def expiry_status(batch):
    css, ic, label = EXPIRY_LABELS[batch.expiry_state]
    if batch.expiry_state == "expiring":
        label = f"Expires in {batch.days_to_expiry} day{'s' if batch.days_to_expiry != 1 else ''}"
    return format_html('<span class="status status--{}">{}{}</span>', css, icon(ic, "s"), label)


STOCK_LABELS = {
    "out": ("out", "x-circle", "Out of stock"),
    "low": ("low", "alert", "Low stock"),
    "ok": ("ok", "check", "In stock"),
}


@register.simple_tag
def stock_status(product):
    qty = getattr(product, "sellable_qty", 0) or 0
    state = "out" if qty <= 0 else "low" if qty <= product.reorder_level else "ok"
    css, ic, label = STOCK_LABELS[state]
    return format_html('<span class="status status--{}">{}{}</span>', css, icon(ic, "s"), label)


@register.simple_tag
def schedule_tag(schedule):
    if schedule.requires_prescription:
        return format_html('<span class="rx">{}{}</span>', icon("rx", "s"), schedule.name)
    return schedule.name
