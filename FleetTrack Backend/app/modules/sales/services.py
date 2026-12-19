"""Sales documents. Posting rules follow frmSalesInvoice / frmSalesReturn: the customer is debited
with the grand total; each line's net value is credited to the sales account, except item types
mapped to a fixed ledger (Salik, traffic fines); taxes go to their tax ledgers; the bill discount
is debited to Discount Allowed."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import delete, func, select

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
from app.modules.accounts.service import get_ledger, group_descendants, tax_ledger_id
from app.shared.money import ZERO, d, q


def _tax_ledger(db, tax_id: int) -> int:
    tax = db.get(m.Tax, tax_id)
    ledger_id = tax_ledger_id(db, tax) if tax else None
    if not ledger_id:
        raise BusinessRuleError(f"Tax {tax_id} has no ledger under Duties & Taxes; re-save the tax to create it")
    return ledger_id


def _check_party(db, ledger_id: int, *, debtors: bool):
    ids = get_legacy_ids()
    allowed = group_descendants(db, ids.group_sundry_debtors if debtors else ids.group_sundry_creditors)
    allowed |= group_descendants(db, ids.group_cash_in_hand) | group_descendants(db, ids.group_bank_account)
    ledger = get_ledger(db, ledger_id)
    if ledger.accountGroupId not in allowed:
        kind = "customer" if debtors else "supplier"
        raise BusinessRuleError(f"'{ledger.ledgerName}' is not a {kind} or cash/bank account")
    return ledger


def _income_ledger(item_type_id: int, sales_account: int) -> int:
    return get_legacy_ids().item_type_ledgers.get(int(item_type_id or 0), sales_account)


class SalesInvoiceService(DocumentService):
    master, detail, detail_fk = m.SalesMaster, m.SalesDetails, "salesMasterId"
    type_of_voucher, label, supports_draft = TypeOfVoucher.SALES_INVOICE, "Sales invoice", True

    def _totals(self, db, p):
        vt = get_voucher_type(db, p.voucherTypeId)
        return compute(db, p.lines, bill_discount=p.billDiscount, tax_applicable=bool(vt.isTaxApplicable))

    def master_values(self, db, p):
        party = _check_party(db, p.ledgerId, debtors=True)
        get_ledger(db, p.salesAccount)
        t = self._totals(db, p)
        return {"date": p.date, "ledgerId": p.ledgerId, "salesAccount": p.salesAccount, "employeeId": p.employeeId or 0,
                "customerName": p.customerName or party.ledgerName, "lpoNo": p.lpoNo or "",
                "creditPeriod": p.creditPeriod, "exchangeRateId": p.exchangeRateId, "narration": p.narration or "",
                "totalAmount": t.totalAmount, "taxAmount": t.taxAmount, "billDiscount": t.billDiscount,
                "grandTotal": t.grandTotal, "additionalCost": ZERO, "POS": False, "counterId": 0,
                "contractId": p.contractId or 0, "contractRefNo": p.contractRefNo or "",
                "trafficFineNo": p.trafficFineNo or "", "vehicleNos": p.vehicleNos or "", "extra1": p.location or ""}

    def detail_values(self, db, p):
        t = self._totals(db, p)
        for line in p.lines:
            if db.get(m.SalesDetailItemType, line.itemTypeId) is None:
                raise NotFound(f"Sales item type {line.itemTypeId} not found")
        return [{"itemTypeId": l.itemTypeId, "vehicleId": l.vehicleId or 0, "description": l.description or "",
                 "qty": q(l.qty), "rate": q(l.rate), "unitId": l.unitId, "discount": c["discount"],
                 "taxId": c["taxId"], "taxAmount": c["taxAmount"], "grossAmount": c["gross"], "netAmount": c["net"],
                 "amount": c["amount"], "extra1": "", "extra2": ""} for l, c in zip(p.lines, t.lines)]

    def write_extra(self, db, master, p):
        for tax_id, amount in self._totals(db, p).tax_by_id.items():
            if amount:
                db.add(m.SalesBillTax(salesMasterId=master.salesMasterId, taxId=tax_id, taxAmount=amount, extra1="", extra2=""))
        db.flush()

    def delete_extra(self, db, master):
        db.execute(delete(m.SalesBillTax).where(m.SalesBillTax.salesMasterId == master.salesMasterId))

    def before_delete(self, db, master):
        if db.scalar(select(m.SalesReturnMaster.salesReturnMasterId).where(
                m.SalesReturnMaster.salesMasterId == master.salesMasterId).limit(1)):
            raise Conflict("This invoice has sales returns; delete them first")

    def before_update(self, db, master_id):
        self.before_delete(db, db.get(m.SalesMaster, master_id) or m.SalesMaster(salesMasterId=master_id))

    def apply(self, db, master, details, ref, allocations):
        rate = rate_of(db, master.exchangeRateId)
        income = defaultdict(lambda: ZERO)
        for det in details:
            income[_income_ledger(det.itemTypeId, master.salesAccount)] += d(det.netAmount)
        entries = [dr(master.ledgerId, d(master.grandTotal) * rate)]
        entries += [cr(lid, amt * rate) for lid, amt in income.items()]
        for bt in db.scalars(select(m.SalesBillTax).where(m.SalesBillTax.salesMasterId == master.salesMasterId)):
            entries.append(cr(_tax_ledger(db, bt.taxId), d(bt.taxAmount) * rate))
        if d(master.billDiscount):
            entries.append(dr(get_legacy_ids().ledger_discount_allowed, d(master.billDiscount) * rate))
        gl.post(db, ref, entries)
        if party_balance.is_bill_by_bill(db, master.ledgerId) and d(master.grandTotal):
            party_balance.record(db, ledger_id=master.ledgerId, side="Dr", ref=ref,
                                 allocations=[Allocation("New", q(d(master.grandTotal) * rate), creditPeriod=master.creditPeriod or 0)],
                                 exchange_rate_id=master.exchangeRateId, contract_id=master.contractId,
                                 narration=master.narration or "")


class SalesReturnService(DocumentService):
    master, detail, detail_fk = m.SalesReturnMaster, m.SalesReturnDetails, "salesReturnMasterId"
    type_of_voucher, label, supports_draft = TypeOfVoucher.SALES_RETURN, "Sales return", True

    def _totals(self, db, p):
        vt = get_voucher_type(db, p.voucherTypeId)
        return compute(db, p.lines, bill_discount=p.discount, tax_applicable=bool(vt.isTaxApplicable))

    def master_values(self, db, p):
        _check_party(db, p.ledgerId, debtors=True)
        get_ledger(db, p.salesAccount)
        if p.salesMasterId:
            invoice = db.get(m.SalesMaster, p.salesMasterId)
            if invoice is None:
                raise NotFound(f"Sales invoice {p.salesMasterId} not found")
            if invoice.ledgerId != p.ledgerId:
                raise BusinessRuleError("The return's customer must match the invoice's customer")
            if p.date < invoice.date:
                raise BusinessRuleError("A return cannot be dated before its invoice")
        t = self._totals(db, p)
        return {"date": p.date, "salesMasterId": p.salesMasterId or 0, "ledgerId": p.ledgerId,
                "salesAccount": p.salesAccount, "employeeId": p.employeeId or 0, "narration": p.narration or "",
                "exchangeRateId": p.exchangeRateId, "taxAmount": t.taxAmount, "totalAmount": t.totalAmount,
                "discount": t.billDiscount, "grandTotal": t.grandTotal}

    def validate(self, db, p, values, details, master_id=None):
        for line in p.lines:
            if not line.salesDetailsId:
                continue
            original = db.get(m.SalesDetails, line.salesDetailsId)
            if original is None or (p.salesMasterId and original.salesMasterId != p.salesMasterId):
                raise BusinessRuleError(f"Invoice line {line.salesDetailsId} does not belong to the invoice")
            returned = select(func.coalesce(func.sum(m.SalesReturnDetails.qty), 0)).where(
                m.SalesReturnDetails.salesDetailsId == line.salesDetailsId)
            if master_id:
                returned = returned.where(m.SalesReturnDetails.salesReturnMasterId != master_id)
            already = d(db.scalar(returned))
            if already + d(line.qty) > d(original.qty):
                raise BusinessRuleError(
                    f"Only {d(original.qty) - already} of invoice line {line.salesDetailsId} can still be returned")

    def detail_values(self, db, p):
        t = self._totals(db, p)
        return [{"itemTypeId": l.itemTypeId, "vehicleId": l.vehicleId or 0, "description": l.description or "",
                 "qty": q(l.qty), "rate": q(l.rate), "unitId": l.unitId, "discount": c["discount"], "taxId": c["taxId"],
                 "taxAmount": c["taxAmount"], "grossAmount": c["gross"], "netAmount": c["net"], "amount": c["amount"],
                 "salesDetailsId": l.salesDetailsId or 0, "extra1": "", "extra2": ""} for l, c in zip(p.lines, t.lines)]

    def write_extra(self, db, master, p):
        for tax_id, amount in self._totals(db, p).tax_by_id.items():
            if amount:
                db.add(m.SalesReturnBillTax(salesReturnMasterId=master.salesReturnMasterId, taxId=tax_id,
                                            taxAmount=amount, extra1="", extra2=""))
        db.flush()

    def delete_extra(self, db, master):
        db.execute(delete(m.SalesReturnBillTax).where(
            m.SalesReturnBillTax.salesReturnMasterId == master.salesReturnMasterId))

    def apply(self, db, master, details, ref, allocations):
        rate = rate_of(db, master.exchangeRateId)
        income = defaultdict(lambda: ZERO)
        for det in details:
            income[_income_ledger(det.itemTypeId, master.salesAccount)] += d(det.netAmount)
        entries = [cr(master.ledgerId, d(master.grandTotal) * rate)]
        entries += [dr(lid, amt * rate) for lid, amt in income.items()]
        for bt in db.scalars(select(m.SalesReturnBillTax).where(
                m.SalesReturnBillTax.salesReturnMasterId == master.salesReturnMasterId)):
            entries.append(dr(_tax_ledger(db, bt.taxId), d(bt.taxAmount) * rate))
        if d(master.discount):
            entries.append(cr(get_legacy_ids().ledger_discount_allowed, d(master.discount) * rate))
        gl.post(db, ref, entries)
        total = q(d(master.grandTotal) * rate)
        if not (party_balance.is_bill_by_bill(db, master.ledgerId) and total):
            return
        allocs: list[Allocation] = []
        invoice = db.get(m.SalesMaster, master.salesMasterId) if master.salesMasterId else None
        if invoice is not None:
            open_bal = party_balance.open_bill_balances(db, master.ledgerId).get(
                (invoice.voucherTypeId, invoice.voucherNo), ZERO)
            settle = min(max(open_bal, ZERO), total)
            if settle > 0:
                allocs.append(Allocation("Against", settle, invoice.voucherTypeId, invoice.voucherNo))
            total -= settle
        if total > 0:
            allocs.append(Allocation("OnAccount", total))
        party_balance.record(db, ledger_id=master.ledgerId, side="Cr", ref=ref, allocations=allocs,
                             exchange_rate_id=master.exchangeRateId, narration=master.narration or "")


class SalesQuotationService(DocumentService):
    master, detail, detail_fk = m.SalesQuotationMaster, m.SalesQuotationDetails, "quotationMasterId"
    type_of_voucher, label, has_accounting = TypeOfVoucher.SALES_QUOTATION, "Sales quotation", False

    def master_values(self, db, p):
        get_ledger(db, p.ledgerId)
        return {"date": p.date, "ledgerId": p.ledgerId, "employeeId": p.employeeId or 0,
                "pricinglevelId": p.pricinglevelId or 0, "exchangeRateId": p.exchangeRateId, "approved": p.approved,
                "narration": p.narration or "", "totalAmount": sum((q(l.qty * l.rate) for l in p.lines), ZERO)}

    def detail_values(self, db, p):
        return [{"itemDescription": l.itemDescription, "unitId": l.unitId, "qty": q(l.qty), "rate": q(l.rate),
                 "amount": q(l.qty * l.rate), "extra1": "", "extra2": ""} for l in p.lines]

    def before_delete(self, db, master):
        if db.scalar(select(m.DeliveryNoteMaster.deliveryNoteMasterId).where(
                m.DeliveryNoteMaster.quotationMasterId == master.quotationMasterId).limit(1)):
            raise Conflict("A delivery note was made from this quotation")


class DeliveryNoteService(DocumentService):
    master, detail, detail_fk = m.DeliveryNoteMaster, m.DeliveryNoteDetails, "deliveryNoteMasterId"
    type_of_voucher, label = TypeOfVoucher.DELIVERY_NOTE, "Delivery note"

    def master_values(self, db, p):
        _check_party(db, p.ledgerId, debtors=True)
        return {"date": p.date, "ledgerId": p.ledgerId, "employeeId": p.employeeId or 0, "orderMasterId": 0,
                "pricinglevelId": 0, "quotationMasterId": p.quotationMasterId or 0, "exchangeRateId": p.exchangeRateId,
                "lrNo": p.lrNo or "", "transportationCompany": p.transportationCompany or "",
                "narration": p.narration or "", "totalAmount": sum((q(l.qty * l.rate) for l in p.lines), ZERO)}

    def detail_values(self, db, p):
        return [{"productId": l.productId, "qty": q(l.qty), "rate": q(l.rate), "unitId": l.unitId,
                 "unitConversionId": 0, "amount": q(l.qty * l.rate), "batchId": l.batchId or 0,
                 "godownId": l.godownId or 0, "rackId": l.rackId or 0, "orderDetails1Id": 0, "quotationDetails1Id": 0,
                 "extra1": "", "extra2": ""} for l in p.lines]

    def apply(self, db, master, details, ref, allocations):
        stock.post(db, ref, [StockLine(x.productId, d(x.qty), d(x.rate), inward=False, unitId=x.unitId,
                                       batchId=x.batchId, godownId=x.godownId, rackId=x.rackId) for x in details])


sales_invoice = SalesInvoiceService()
sales_return = SalesReturnService()
sales_quotation = SalesQuotationService()
delivery_note = DeliveryNoteService()
