"""One report definition, three outputs: JSON for the frontend, PDF for printing, Excel for analysis."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any, Literal

from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

Kind = Literal["text", "money", "number", "date", "datetime"]
Format = Literal["json", "pdf", "xlsx"]


@dataclass
class Col:
    key: str
    label: str
    kind: Kind = "text"


@dataclass
class Report:
    title: str
    columns: list[Col]
    rows: list[dict]
    subtitle: str = ""
    totals: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    company: str = ""

    def as_json(self) -> dict:
        return {"title": self.title, "subtitle": self.subtitle, "company": self.company,
                "columns": [c.__dict__ for c in self.columns], "rows": self.rows, "totals": self.totals,
                "summary": self.summary}


def _fmt(value, kind: Kind) -> str:
    if value is None or value == "":
        return ""
    if kind == "money":
        return f"{Decimal(value):,.2f}"
    if kind == "number":
        d = Decimal(value)
        return f"{d:,.0f}" if d == d.to_integral() else f"{d:,.4f}".rstrip("0").rstrip(".")
    if kind in ("date", "datetime") and isinstance(value, (date, datetime)):
        return value.strftime("%d/%m/%Y %H:%M" if kind == "datetime" else "%d/%m/%Y")
    return str(value)


def _filename(report: Report, ext: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in " -_" else "" for ch in report.title).strip().replace(" ", "-")
    return f"{safe or 'report'}.{ext}"


def to_pdf(report: Report) -> bytes:
    buffer = BytesIO()
    wide = len(report.columns) > 6
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4) if wide else A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=report.title)
    styles = getSampleStyleSheet()
    cell = styles["BodyText"].clone("cell", fontSize=7.5, leading=9)
    right = cell.clone("cell_right", alignment=2)
    story = []
    if report.company:
        story.append(Paragraph(f"<b>{report.company}</b>", styles["Title"]))
    story.append(Paragraph(f"<b>{report.title}</b>", styles["Heading2"]))
    if report.subtitle:
        story.append(Paragraph(report.subtitle, styles["Normal"]))
    story.append(Spacer(1, 4 * mm))
    header = [Paragraph(f"<b>{c.label}</b>", cell) for c in report.columns]
    data = [header] + [[Paragraph(_fmt(r.get(c.key), c.kind), right if c.kind in ("money", "number") else cell)
                        for c in report.columns] for r in report.rows]
    if report.totals:
        data.append([Paragraph(f"<b>{_fmt(report.totals.get(c.key), c.kind)}</b>" if c.key in report.totals
                               else ("<b>Total</b>" if i == 0 else ""), cell) for i, c in enumerate(report.columns)])
    table = Table(data, repeatRows=1)
    style = [("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, c in enumerate(report.columns):
        if c.kind in ("money", "number"):
            style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
    if report.totals:
        style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f5f5f5")))
    table.setStyle(TableStyle(style))
    story.append(table)
    if report.summary:
        story.append(Spacer(1, 4 * mm))
        for key, value in report.summary.items():
            text = _fmt(value, "money") if isinstance(value, (Decimal, int, float)) else value
            story.append(Paragraph(f"{key}: <b>{text}</b>", styles["Normal"]))
    doc.build(story)
    return buffer.getvalue()


def to_xlsx(report: Report) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = report.title[:31]
    row = 1
    for line in (report.company, report.title, report.subtitle):
        if line:
            ws.cell(row=row, column=1, value=line).font = Font(bold=line != report.subtitle, size=12 if line == report.title else 11)
            row += 1
    row += 1
    for i, c in enumerate(report.columns, start=1):
        cell = ws.cell(row=row, column=i, value=c.label)
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="EEF2F8")
    header_row = row
    for r in report.rows:
        row += 1
        for i, c in enumerate(report.columns, start=1):
            value = r.get(c.key)
            if c.kind in ("money", "number") and value not in (None, ""):
                value = float(Decimal(value))
            cell = ws.cell(row=row, column=i, value=value)
            if c.kind == "money":
                cell.number_format = "#,##0.00"
            elif c.kind == "date":
                cell.number_format = "dd/mm/yyyy"
            elif c.kind == "datetime":
                cell.number_format = "dd/mm/yyyy hh:mm"
    if report.totals:
        row += 1
        for i, c in enumerate(report.columns, start=1):
            value = report.totals.get(c.key, "Total" if i == 1 else None)
            if c.key in report.totals and c.kind in ("money", "number"):
                value = float(Decimal(value))
            cell = ws.cell(row=row, column=i, value=value)
            cell.font = Font(bold=True)
            if c.kind == "money":
                cell.number_format = "#,##0.00"
    if report.summary:
        row += 2
        for key, value in report.summary.items():
            ws.cell(row=row, column=1, value=key).font = Font(bold=True)
            ws.cell(row=row, column=2, value=float(value) if isinstance(value, Decimal) else value)
            row += 1
    for i, c in enumerate(report.columns, start=1):
        width = max([len(c.label)] + [len(_fmt(r.get(c.key), c.kind)) for r in report.rows[:500]]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 8), 50)
        if c.kind in ("money", "number"):
            for cells in ws.iter_rows(min_row=header_row, min_col=i, max_col=i):
                cells[0].alignment = Alignment(horizontal="right")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def respond(report: Report, fmt: Format):
    if fmt == "pdf":
        return Response(to_pdf(report), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{_filename(report, "pdf")}"'})
    if fmt == "xlsx":
        return Response(to_xlsx(report),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{_filename(report, "xlsx")}"'})
    return report.as_json()
