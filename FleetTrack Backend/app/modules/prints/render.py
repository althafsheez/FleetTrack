"""PDF layout shared by every printed voucher and invoice."""
from dataclasses import dataclass, field
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


@dataclass
class PrintDoc:
    title: str
    number: str
    date: str
    header: list[tuple[str, str]] = field(default_factory=list)     # label, value
    columns: list[tuple[str, str]] = field(default_factory=list)    # label, "text" | "money" | "number"
    lines: list[list] = field(default_factory=list)
    totals: list[tuple[str, Decimal]] = field(default_factory=list)
    narration: str = ""
    amount_words: str = ""
    status: str = ""
    letterhead: dict = field(default_factory=dict)
    footer_note: str = ""


def _fmt(value, kind: str) -> str:
    if value is None or value == "":
        return ""
    if kind == "money":
        return f"{Decimal(value):,.2f}"
    if kind == "number":
        d = Decimal(value)
        return f"{d:,.0f}" if d == d.to_integral() else f"{d.normalize():,f}"
    return str(value)


PAGE_WIDTH = A4[0] - 30 * mm


def _widths(columns) -> list[float]:
    """Narrow serial and number columns; text columns share the rest (descriptions get twice as much)."""
    fixed = {"#": 8 * mm}
    widths, flex = [], []
    for label, kind in columns:
        if label in fixed:
            widths.append(fixed[label])
        elif kind == "number":
            widths.append(14 * mm)
        elif kind == "money":
            widths.append(24 * mm)
        else:
            widths.append(None)
            flex.append(2 if label.lower() in ("description", "account", "particulars") else 1)
    spare = max(PAGE_WIDTH - sum(w for w in widths if w), 30 * mm)
    unit = spare / (sum(flex) or 1)
    it = iter(flex)
    return [w if w is not None else unit * next(it) for w in widths]


def render(doc: PrintDoc) -> bytes:
    buffer = BytesIO()
    pdf = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm,
                            bottomMargin=15 * mm, title=f"{doc.title} {doc.number}")
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    cell = styles["BodyText"].clone("cell", fontSize=8.5, leading=10.5)
    cell_right = cell.clone("cell_right", alignment=2)
    story = []
    lh = doc.letterhead
    if lh:
        story.append(Paragraph(f"<b>{lh.get('name', '')}</b>", styles["Title"]))
        details = " · ".join(x for x in (lh.get("address"), lh.get("phone"), lh.get("email")) if x)
        if details:
            story.append(Paragraph(details, small))
        if lh.get("trn"):
            story.append(Paragraph(f"TRN: {lh['trn']}", small))
        story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"<b>{doc.title}</b>" + (f"  <font size=8 color='#b00'>[{doc.status}]</font>" if doc.status else ""),
                           styles["Heading2"]))
    meta = [("No.", doc.number), ("Date", doc.date)] + doc.header
    pairs = [[Paragraph(f"<b>{k}</b>", cell), Paragraph(str(v or "-"), cell)] for k, v in meta]
    half = (len(pairs) + 1) // 2
    left, right = pairs[:half], pairs[half:] + [["", ""]] * (half - len(pairs[half:]))
    grid = Table([l + r for l, r in zip(left, right)], colWidths=[28 * mm, 62 * mm, 28 * mm, 62 * mm])
    grid.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [grid, Spacer(1, 5 * mm)]
    if doc.columns:
        head = [Paragraph(f"<b>{label}</b>", cell) for label, _ in doc.columns]
        body = [[Paragraph(_fmt(v, kind), cell_right if kind in ("money", "number") else cell)
                 for v, (_, kind) in zip(row, doc.columns)] for row in doc.lines]
        table = Table([head] + body, repeatRows=1, colWidths=_widths(doc.columns))
        style = [("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")),
                 ("VALIGN", (0, 0), (-1, -1), "TOP")]
        for i, (_, kind) in enumerate(doc.columns):
            if kind in ("money", "number"):
                style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
        table.setStyle(TableStyle(style))
        story.append(table)
    if doc.totals:
        story.append(Spacer(1, 3 * mm))
        rows = [[Paragraph(f"<b>{k}</b>", cell), Paragraph(f"<b>{_fmt(v, 'money')}</b>", cell_right)] for k, v in doc.totals]
        t = Table(rows, colWidths=[45 * mm, 35 * mm], hAlign="RIGHT")
        t.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("LINEABOVE", (0, -1), (-1, -1), 0.75, colors.black)]))
        story.append(t)
    if doc.amount_words:
        story += [Spacer(1, 3 * mm), Paragraph(f"<b>Amount in words:</b> {doc.amount_words}", cell)]
    if doc.narration:
        story += [Spacer(1, 3 * mm), Paragraph(f"<b>Narration:</b> {doc.narration}", cell)]
    if doc.footer_note:
        story += [Spacer(1, 3 * mm), Paragraph(doc.footer_note, small)]
    story.append(Spacer(1, 18 * mm))
    sign = Table([["Prepared by", "Checked by", "Received / Authorised"]], colWidths=[60 * mm] * 3)
    sign.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8),
                              ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    story.append(sign)
    pdf.build(story)
    return buffer.getvalue()
