"""Purchase documents (frmPurchaseInvoice / frmPurchaseOrder). A purchase invoice credits the supplier
with the grand total, debits the purchase account with the net value and each tax ledger with its
tax, credits Discount Received with the bill discount, and receives inventory lines into stock."""
from sqlalchemy import delete, select

from app.accounting import ledger as gl
from app.accounting import party_balance, stock
from app.accounting.documents import DocumentService
from app.accounting.exchange import rate_of
from app.accounting.ledger import cr, dr
from app.accounting.party_balance import Allocation
from app.accounting.stock import StockLine
from app.accounting.trade import compute
from app.accounting.voucher_types import TypeOfVoucher, get_voucher_type
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.accounts.service import get_ledger
from app.modules.sales.services import _check_party, _tax_ledger
from app.shared.money import ZERO, d, q


def _location(godown, rack, batch) -> str:
    return f"loc:{godown or 0}:{rack or 0}:{batch or 0}"


def _parse_location(value: str | None) -> tuple[int | None, int | None, int | None]:
    if value and value.startswith("loc:"):
        parts = [int(x) or None for x in value[4:].split(":")]
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
    return None, None, None


class PurchaseInvoiceService(DocumentService):
    master, detail, detail_fk = m.PurchaseMaster, m.PurchaseDetails, "purchaseMasterId"
    type_of_voucher, label, supports_draft = TypeOfVoucher.PURCHASE_INVOICE, "Purchase invoice", True

    def _totals(self, db, p):
        vt = get_voucher_type(db, p.voucherTypeId)
        return compute(db, p.lines, bill_discount=p.billDiscount, tax_applicable=bool(vt.isTaxApplicable))

    def master_values(self, db, p):
        _check_party(db, p.ledgerId, debtors=False)
        get_ledger(db, p.purchaseAccount)
        if p.purchaseOrderMasterId:
            order = db.get(m.PurchaseOrderMaster, p.purchaseOrderMasterId)
            if order is None:
                raise NotFound(f"Purchase order {p.purchaseOrderMasterId} not found")
            if order.cancelled:
                raise BusinessRuleError("The purchase order is cancelled")
        t = self._totals(db, p)
        has_stock = any(l.productId for l in p.lines)
        return {"date": p.date, "ledgerId": p.ledgerId, "purchaseAccount": p.purchaseAccount,
                "vendorInvoiceNo": p.vendorInvoiceNo or "", "vendorInvoiceDate": p.vendorInvoiceDate or p.date,
                "creditPeriod": str(p.creditPeriod), "exchangeRateId": p.exchangeRateId, "narration": p.narration or "",
                "purchaseOrderMasterId": p.purchaseOrderMasterId or 0, "totalTax": t.taxAmount,
                "billDiscount": t.billDiscount, "grandTotal": t.grandTotal, "totalAmount": t.totalAmount,
                "lrNo": p.lrNo or "", "transportationCompany": p.transportationCompany or "",
                "isMiscPurchase": p.isMiscPurchase, "isFaPurchase": p.isFaPurchase, "isInvPurchase": has_stock}

    def validate(self, db, p, values, details, master_id=None):
        for line in p.lines:
            if line.productId and db.get(m.Product, line.productId) is None:
                raise NotFound(f"Product {line.productId} not found")
            if not line.productId and not line.description:
                raise BusinessRuleError("Lines without a product need a description")

    def detail_values(self, db, p):
        t = self._totals(db, p)
        rows = []
        for l, c in zip(p.lines, t.lines):
            unit = l.unitId
            if l.productId and not unit:
                unit = db.get(m.Product, l.productId).unitId
            rows.append({"productId": l.productId or 0, "vehicleId": l.vehicleId or 0, "description": l.description or "",
                         "qty": q(l.qty), "rate": q(l.rate), "unitId": unit or 1, "taxId": c["taxId"],
                         "taxAmount": c["taxAmount"], "grossAmount": c["gross"], "amount": c["amount"],
                         "orderDetailsId": l.orderDetailsId or 0, "extra2": "",
                         # tbl_PurchaseDetails has no godown/rack/batch columns: keep them in extra1 so a draft
                         # posted later still receives stock into the right place.
                         "extra1": _location(l.godownId, l.rackId, l.batchId)})
        return rows

    def write_extra(self, db, master, p):
        for tax_id, amount in self._totals(db, p).tax_by_id.items():
            if amount:
                db.add(m.PurchaseBillTax(purchaseMasterId=master.purchaseMasterId, taxId=tax_id, taxAmount=amount,
                                         extra1="", extra2=""))
        db.flush()

    def delete_extra(self, db, master):
        db.execute(delete(m.PurchaseBillTax).where(m.PurchaseBillTax.purchaseMasterId == master.purchaseMasterId))

    def before_delete(self, db, master):
        if db.scalar(select(m.FinanceHeader.financeHeaderId).where(
                m.FinanceHeader.purchaseMasterId == master.purchaseMasterId).limit(1)):
            raise Conflict("A vehicle finance schedule references this purchase")

    def apply(self, db, master, details, ref, allocations):
        ids = get_legacy_ids()
        rate = rate_of(db, master.exchangeRateId)
        entries = [cr(master.ledgerId, d(master.grandTotal) * rate),
                   dr(master.purchaseAccount, d(master.totalAmount) * rate)]
        for bt in db.scalars(select(m.PurchaseBillTax).where(m.PurchaseBillTax.purchaseMasterId == master.purchaseMasterId)):
            entries.append(dr(_tax_ledger(db, bt.taxId), d(bt.taxAmount) * rate))
        if d(master.billDiscount):
            entries.append(cr(ids.ledger_discount_received, d(master.billDiscount) * rate))
        gl.post(db, ref, entries)
        lines = []
        for x in details:
            if x.productId:
                godown, rack, batch = _parse_location(x.extra1)
                lines.append(StockLine(x.productId, d(x.qty), d(x.rate) * rate, inward=True, unitId=x.unitId,
                                       godownId=godown, rackId=rack, batchId=batch))
        stock.post(db, ref, lines)
        if party_balance.is_bill_by_bill(db, master.ledgerId) and d(master.grandTotal):
            party_balance.record(db, ledger_id=master.ledgerId, side="Cr", ref=ref,
                                 allocations=[Allocation("New", q(d(master.grandTotal) * rate),
                                                         creditPeriod=int(master.creditPeriod or 0))],
                                 exchange_rate_id=master.exchangeRateId, narration=master.narration or "")


class PurchaseOrderService(DocumentService):
    master, detail, detail_fk = m.PurchaseOrderMaster, m.PurchaseOrderDetails, "purchaseOrderMasterId"
    type_of_voucher, label, has_accounting = TypeOfVoucher.PURCHASE_ORDER, "Purchase order", False

    def master_values(self, db, p):
        _check_party(db, p.ledgerId, debtors=False)
        return {"date": p.date, "ledgerId": p.ledgerId, "dueDate": p.dueDate or p.date, "employeeId": p.employeeId or 0,
                "exchangeRateId": p.exchangeRateId, "cancelled": p.cancelled, "narration": p.narration or "",
                "totalAmount": sum((q(l.qty * l.rate) for l in p.lines), ZERO)}

    def detail_values(self, db, p):
        return [{"itemDescription": l.itemDescription, "vehicleId": l.vehicleId or 0, "qty": q(l.qty),
                 "rate": q(l.rate), "unitId": l.unitId, "amount": q(l.qty * l.rate), "extra1": "", "extra2": ""}
                for l in p.lines]

    def before_delete(self, db, master):
        if db.scalar(select(m.PurchaseMaster.purchaseMasterId).where(
                m.PurchaseMaster.purchaseOrderMasterId == master.purchaseOrderMasterId).limit(1)):
            raise Conflict("A purchase invoice was made from this order; cancel it instead")


purchase_invoice = PurchaseInvoiceService()
purchase_order = PurchaseOrderService()
