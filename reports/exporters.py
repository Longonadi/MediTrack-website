"""Excel and PDF renderers for a Report."""
import io
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

NUMERIC = {"int", "money", "percent"}


def cell_text(value, kind, symbol=""):
    if value is None or value == "":
        return ""
    if kind == "money":
        return f"{symbol}{Decimal(value):,.2f}"
    if kind == "percent":
        return f"{Decimal(value):.1f}%"
    if kind == "int":
        return f"{int(value):,}"
    if kind == "date" and isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def to_xlsx(report, business):
    wb = Workbook()
    ws = wb.active
    ws.title = report.title[:31]
    ws.append([report.title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"{business.name}. {report.period}"])
    ws.append([report.description])
    ws.append([])
    header_row = ws.max_row + 1
    ws.append([c.label for c in report.columns])
    for i, _ in enumerate(report.columns, start=1):
        cell = ws.cell(row=header_row, column=i)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E9EDEF")
    for row in report.rows:
        values = []
        for c in report.columns:
            v = row.get(c.key, "")
            if c.kind in ("money", "percent") and v != "":
                v = float(v)
            values.append(v)
        ws.append(values)
        r = ws.max_row
        for i, c in enumerate(report.columns, start=1):
            if c.kind == "money":
                ws.cell(row=r, column=i).number_format = "#,##0.00"
            elif c.kind == "date":
                ws.cell(row=r, column=i).number_format = "dd mmm yyyy"
            elif c.kind == "percent":
                ws.cell(row=r, column=i).number_format = '0.0"%"'
    if report.totals:
        ws.append([float(report.totals.get(c.key)) if c.kind in ("money", "percent") and report.totals.get(c.key) not in (None, "")
                   else report.totals.get(c.key, "") for c in report.columns])
        r = ws.max_row
        for i, c in enumerate(report.columns, start=1):
            ws.cell(row=r, column=i).font = Font(bold=True)
            if c.kind == "money":
                ws.cell(row=r, column=i).number_format = "#,##0.00"
    for i, c in enumerate(report.columns, start=1):
        width = max([len(c.label)] + [len(cell_text(r.get(c.key), c.kind)) for r in report.rows[:500]] + [8])
        ws.column_dimensions[get_column_letter(i)].width = min(48, width + 2)
        if c.kind in NUMERIC:
            for cell in ws[get_column_letter(i)][header_row - 1:]:
                cell.alignment = Alignment(horizontal="right")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(report, business):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=report.title, author=business.name)
    ink = colors.HexColor("#14212B")
    muted = colors.HexColor("#4B5B67")
    h = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=ink)
    sub = ParagraphStyle("s", fontName="Helvetica", fontSize=9.5, leading=13, textColor=muted)
    cell = ParagraphStyle("c", fontName="Helvetica", fontSize=8.5, leading=11, textColor=ink)
    cell_r = ParagraphStyle("cr", parent=cell, alignment=2)
    head = ParagraphStyle("hd", parent=cell, fontName="Helvetica-Bold")
    head_r = ParagraphStyle("hdr", parent=head, alignment=2)
    symbol = "NGN " if business.currency_symbol == "₦" else business.currency_symbol  # base PDF fonts lack the naira sign

    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = [Paragraph(esc(report.title), h), Spacer(1, 3 * mm),
             Paragraph(esc(f"{business.name}. {report.period}"), sub),
             Paragraph(esc(report.description), sub), Spacer(1, 5 * mm)]
    data = [[Paragraph(esc(c.label), head_r if c.kind in NUMERIC else head) for c in report.columns]]
    for row in report.rows:
        data.append([Paragraph(esc(cell_text(row.get(c.key), c.kind, symbol)), cell_r if c.kind in NUMERIC else cell) for c in report.columns])
    if report.totals:
        tot = ParagraphStyle("t", parent=cell, fontName="Helvetica-Bold")
        tot_r = ParagraphStyle("tr", parent=tot, alignment=2)
        data.append([Paragraph(esc(cell_text(report.totals.get(c.key), c.kind, symbol)), tot_r if c.kind in NUMERIC else tot) for c in report.columns])
    if len(data) == 1:
        story.append(Paragraph("No records for this period.", sub))
    else:
        table = LongTable(data, repeatRows=1, hAlign="LEFT")
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9EDEF")),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#C9D1D7")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if report.totals:
            style.append(("LINEABOVE", (0, -1), (-1, -1), 1.2, ink))
        table.setStyle(TableStyle(style))
        story.append(table)
    doc.build(story)
    return buf.getvalue()
