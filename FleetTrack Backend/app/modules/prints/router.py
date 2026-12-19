"""GET /prints/{kind}/{id}.pdf: printable PDF of any voucher or invoice."""

from typing import Callable

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import select

from pydantic import EmailStr, Field

from app.core.mail import send_mail
from app.shared.schemas import APIModel
from app.core.exceptions import NotFound
from app.db import models as m
from app.modules.inventory import service as inv
from app.modules.purchase import services as pur
from app.modules.sales import services as sal
from app.modules.vouchers import services as vou
from app.shared.deps import DbSession, has_privilege, CurrentUserDep
from app.core.exceptions import Forbidden
from app.shared.money import ZERO, d

from .render import PrintDoc, render
from .words import amount_in_words

router = APIRouter(prefix="/prints", tags=["Prints"])


def _ledger_names(db, ids) -> dict:
    ids = {i for i in ids if i}
    return dict(db.execute(select(m.AccountLedger.ledgerId, m.AccountLedger.ledgerName)
                           .where(m.AccountLedger.ledgerId.in_(ids))).all()) if ids else {}


def _letterhead(db) -> dict:
    c = db.scalar(select(m.Company).order_by(m.Company.companyId))
    if c is None:
        return {}
    return {"name": c.companyName, "address": c.address, "phone": c.phone or c.mobile, "email": c.emailId, "trn": c.tin}


def _currency(db) -> tuple[str, str]:
    c = db.scalar(select(m.Company).order_by(m.Company.companyId))
    cur = db.get(m.Currency, c.currencyId) if c and c.currencyId else None
    return (cur.currencyName or "Dirhams", cur.subunitName or "Fils") if cur else ("Dirhams", "Fils")


def _date(value) -> str:
    return value.strftime("%d/%m/%Y") if value else ""


def _status(master) -> str:
    return "DRAFT" if getattr(master, "isPosted", True) is False else ""


def _cash(title: str, party_label: str):
    def build(db, master, details) -> PrintDoc:
        names = _ledger_names(db, [master.ledgerId] + [x.ledgerId for x in details])
        lines = [[i, names.get(x.ledgerId, ""), x.chequeNo or "", _date(x.chequeDate) if x.chequeNo else "", d(x.amount)]
                 for i, x in enumerate(details, 1)]
        return PrintDoc(title, master.invoiceNo, _date(master.date), [(party_label, names.get(master.ledgerId, ""))],
                        [("#", "number"), ("Account", "text"), ("Cheque no.", "text"), ("Cheque date", "text"), ("Amount", "money")],
                        lines, [("Total", d(master.totalAmount))], master.narration or "", status=_status(master))
    return build


def _journal(title: str):
    def build(db, master, details) -> PrintDoc:
        names = _ledger_names(db, [x.ledgerId for x in details])
        lines = [[i, names.get(x.ledgerId, ""), d(x.debit) or None, d(x.credit) or None] for i, x in enumerate(details, 1)]
        return PrintDoc(title, master.invoiceNo, _date(master.date), [],
                        [("#", "number"), ("Account", "text"), ("Debit", "money"), ("Credit", "money")], lines,
                        [("Total", sum((d(x.debit) for x in details), ZERO))], master.narration or "")
    return build


def _contra(db, master, details) -> PrintDoc:
    names = _ledger_names(db, [master.ledgerId] + [x.ledgerId for x in details])
    lines = [[i, names.get(x.ledgerId, ""), x.chequeNo or "", d(x.amount)] for i, x in enumerate(details, 1)]
    return PrintDoc("Contra Voucher", master.invoiceNo, _date(master.date),
                    [("Account", names.get(master.ledgerId, "")), ("Type", master.type)],
                    [("#", "number"), ("Account", "text"), ("Cheque no.", "text"), ("Amount", "money")], lines,
                    [("Total", d(master.totalAmount))], master.narration or "")


def _pdc(title: str):
    def build(db, master, details) -> PrintDoc:
        names = _ledger_names(db, [master.ledgerId, master.bankId])
        return PrintDoc(title, master.invoiceNo, _date(master.date),
                        [("Party", names.get(master.ledgerId, "")), ("Bank", names.get(master.bankId, "")),
                         ("Cheque no.", master.chequeNo), ("Cheque date", _date(master.chequeDate))],
                        [], [], [("Amount", d(master.amount))], master.narration or "")
    return build


def _sales(title: str, total_attr: str = "grandTotal", discount_attr: str = "billDiscount"):
    def build(db, master, details) -> PrintDoc:
        names = _ledger_names(db, [master.ledgerId])
        types = dict(db.execute(select(m.SalesDetailItemType.ItemType, m.SalesDetailItemType.ItemTypeName)).all())
        plates = dict(db.execute(select(m.VtVehVehicleMaster.VehicleId, m.VtVehVehicleMaster.PlateNo)).all())
        lines = [[i, types.get(x.itemTypeId, ""), x.description or "", plates.get(x.vehicleId, ""), d(x.qty), d(x.rate),
                  d(x.taxAmount), d(x.amount)] for i, x in enumerate(details, 1)]
        header = [("Customer", getattr(master, "customerName", None) or names.get(master.ledgerId, ""))]
        party = db.get(m.AccountLedger, master.ledgerId)
        if party and party.tin:
            header.append(("Customer TRN", party.tin))
        if getattr(master, "contractRefNo", None):
            header.append(("Agreement", master.contractRefNo))
        if getattr(master, "lpoNo", None):
            header.append(("LPO", master.lpoNo))
        totals = [("Net", d(master.totalAmount)), ("VAT", d(master.taxAmount))]
        if d(getattr(master, discount_attr, 0)):
            totals.append(("Discount", -d(getattr(master, discount_attr))))
        totals.append(("Total", d(getattr(master, total_attr))))
        return PrintDoc(title, master.invoiceNo, _date(master.date), header,
                        [("#", "number"), ("Item", "text"), ("Description", "text"), ("Vehicle", "text"), ("Qty", "number"),
                         ("Rate", "money"), ("VAT", "money"), ("Amount", "money")],
                        lines, totals, master.narration or "", status=_status(master))
    return build


def _purchase(db, master, details) -> PrintDoc:
    names = _ledger_names(db, [master.ledgerId])
    products = dict(db.execute(select(m.Product.productId, m.Product.productName)).all())
    lines = [[i, products.get(x.productId, "") or x.description or "", d(x.qty), d(x.rate), d(x.taxAmount), d(x.amount)]
             for i, x in enumerate(details, 1)]
    totals = [("Net", d(master.totalAmount)), ("VAT", d(master.totalTax))]
    if d(master.billDiscount):
        totals.append(("Discount", -d(master.billDiscount)))
    totals.append(("Total", d(master.grandTotal)))
    return PrintDoc("Purchase Invoice", master.invoiceNo, _date(master.date),
                    [("Supplier", names.get(master.ledgerId, "")), ("Supplier invoice", master.vendorInvoiceNo)],
                    [("#", "number"), ("Item", "text"), ("Qty", "number"), ("Rate", "money"), ("VAT", "money"), ("Amount", "money")],
                    lines, totals, master.narration or "", status=_status(master))


def _simple_lines(title: str, party_label: str, desc_attr: str):
    def build(db, master, details) -> PrintDoc:
        names = _ledger_names(db, [master.ledgerId])
        products = dict(db.execute(select(m.Product.productId, m.Product.productName)).all())
        lines = [[i, getattr(x, desc_attr, None) or products.get(getattr(x, "productId", None), ""), d(x.qty), d(x.rate),
                  d(x.amount)] for i, x in enumerate(details, 1)]
        return PrintDoc(title, master.invoiceNo, _date(master.date), [(party_label, names.get(master.ledgerId, ""))],
                        [("#", "number"), ("Item", "text"), ("Qty", "number"), ("Rate", "money"), ("Amount", "money")],
                        lines, [("Total", d(master.totalAmount))], master.narration or "")
    return build


def _stock(title: str):
    def build(db, master, details) -> PrintDoc:
        products = dict(db.execute(select(m.Product.productId, m.Product.productName)).all())
        lines = [[i, products.get(x.productId, ""), getattr(x, "consumptionOrProduction", "") or "", d(x.qty), d(x.rate),
                  d(x.amount)] for i, x in enumerate(details, 1)]
        return PrintDoc(title, master.invoiceNo, _date(master.date), [],
                        [("#", "number"), ("Product", "text"), ("Type", "text"), ("Qty", "number"), ("Rate", "money"),
                         ("Amount", "money")], lines, [], master.narration or "")
    return build


KINDS: dict[str, tuple[object, str, Callable, bool]] = {
    # kind: (service, privilege form, builder, show amount in words)
    "payment-vouchers": (vou.payment, "frmPaymentVoucher", _cash("Payment Voucher", "Paid from"), True),
    "receipt-vouchers": (vou.receipt, "frmReceiptVoucher", _cash("Receipt Voucher", "Received into"), True),
    "journal-vouchers": (vou.journal, "frmJournalVoucher", _journal("Journal Voucher"), False),
    "credit-notes": (vou.credit_note, "frmCreditNote", _journal("Credit Note"), True),
    "debit-notes": (vou.debit_note, "frmDebitNote", _journal("Debit Note"), True),
    "contra-vouchers": (vou.contra, "frmContraVoucher", _contra, False),
    "pdc-payables": (vou.pdc_payable, "frmPdcPayable", _pdc("PDC Payable"), True),
    "pdc-receivables": (vou.pdc_receivable, "frmPdcReceivable", _pdc("PDC Receivable"), True),
    "sales-invoices": (sal.sales_invoice, "frmSalesInvoice", _sales("Tax Invoice"), True),
    "sales-returns": (sal.sales_return, "frmSalesReturn", _sales("Credit Note (Sales Return)", discount_attr="discount"), True),
    "sales-quotations": (sal.sales_quotation, "frmSalesQuotation", _simple_lines("Quotation", "Customer", "itemDescription"), False),
    "delivery-notes": (sal.delivery_note, "frmDeliveryNote", _simple_lines("Delivery Note", "Customer", "description"), False),
    "purchase-invoices": (pur.purchase_invoice, "frmPurchaseInvoice", _purchase, True),
    "purchase-orders": (pur.purchase_order, "frmPurchaseOrder", _simple_lines("Purchase Order", "Supplier", "itemDescription"), False),
    "stock-journals": (inv.stock_journal, "frmStockJournal", _stock("Stock Journal"), False),
    "physical-stocks": (inv.physical_stock, "frmPhysicalStock", _stock("Physical Stock"), False),
}


def build_pdf(db, user, kind: str, master_id: int, letterhead: bool = True) -> tuple[bytes, str]:
    if kind not in KINDS:
        raise NotFound(f"Unknown document type '{kind}'. Use one of: {', '.join(KINDS)}")
    service, form, build, words = KINDS[kind]
    if not has_privilege(db, user, form, "View"):
        raise Forbidden(f"You do not have the 'View' privilege on {form}")
    loaded = service.get(db, master_id)
    doc = build(db, loaded.master, loaded.details)
    if letterhead:
        doc.letterhead = _letterhead(db)
    if words and doc.totals:
        doc.amount_words = amount_in_words(doc.totals[-1][1], *_currency(db))
    vt = db.get(m.VoucherType, loaded.master.voucherTypeId)
    if vt is not None:
        if vt.voucherTypeName and kind not in ("sales-invoices",):
            doc.title = vt.voucherTypeName
        doc.footer_note = vt.declaration or ""
    filename = f"{kind}-{loaded.master.invoiceNo or master_id}".replace("/", "-") + ".pdf"
    return render(doc), filename


@router.get("/{kind}/{master_id}.pdf", response_class=Response, summary="Printable PDF of a voucher or invoice")
def print_pdf(kind: str, master_id: int, db: DbSession, user: CurrentUserDep,
              letterhead: bool = Query(True, description="Include the company name, address and TRN")):
    pdf, filename = build_pdf(db, user, kind, master_id, letterhead)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})


class EmailIn(APIModel):
    to: list[EmailStr] = Field(min_length=1, max_length=10)
    cc: list[EmailStr] = Field([], max_length=10)
    subject: str | None = Field(None, max_length=200)
    message: str = Field("Please find the document attached.", max_length=5000)
    letterhead: bool = True


@router.post("/{kind}/{master_id}/email", summary="Email the printable PDF to the given addresses")
def email_pdf(kind: str, master_id: int, body: EmailIn, db: DbSession, user: CurrentUserDep):
    pdf, filename = build_pdf(db, user, kind, master_id, body.letterhead)
    subject = body.subject or filename.removesuffix(".pdf").replace("-", " ").title()
    send_mail(body.to, subject, body.message, attachments=[(filename, pdf)], cc=body.cc)
    return {"sent": True, "to": body.to, "cc": body.cc, "attachment": filename}

