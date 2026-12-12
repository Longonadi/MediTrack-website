from django import template

from reports.exporters import cell_text

register = template.Library()


@register.simple_tag(takes_context=True)
def report_cell(context, row, column):
    business = context.get("business")
    return cell_text(row.get(column.key) if row else "", column.kind, business.currency_symbol if business else "")
