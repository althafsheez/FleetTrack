"""Posting rules for the accounting vouchers, taken from the desktop forms
(frmPaymentVoucher, frmReceiptVoucher, frmJournalVoucher, frmContraVoucher, frmPdcPayable,
frmPdcReceivable, frmPdcClearance, frmCreditNote, frmDebitNote)."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounting import ledger as gl
from app.accounting import party_balance
from app.accounting.documents import AllocationMap, DocumentService
from app.accounting.exchange import rate_of
from app.accounting.ledger import VoucherRef, cr, dr
from app.accounting.party_balance import Allocation
from app.accounting.voucher_types import TypeOfVoucher
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.accounts.service import assert_cash_or_bank, get_ledger
from app.shared.money import ZERO, d, q


def _allocs(items) -> list[Allocation]:
    return [Allocation(a.referenceType, a.amount, a.againstVoucherTypeId, a.againstVoucherNo, a.creditPeriod,
                       a.contractId) for a in items]


def _party_allocations(db: Session, lines, amount_of) -> AllocationMap:
    """Bill-by-bill ledgers need references; default to OnAccount for the full line."""
    result: AllocationMap = defaultdict(list)
    for line in lines:
        ledger = get_ledger(db, line.ledgerId)
        if line.allocations and not ledger.billByBill:
            raise BusinessRuleError(f"'{ledger.ledgerName}' is not maintained bill-by-bill; remove its allocations")
        if ledger.billByBill:
            result[line.ledgerId].extend(_allocs(line.allocations) or [Allocation("OnAccount", amount_of(line))])
    return dict(result)


# ------------------------------------------------------------------ payment / receipt
class _CashVoucher(DocumentService):
    supports_draft = True
    detail_fk: str
    party_dr: bool  # payment debits the line ledgers, receipt credits them

    def master_values(self, db, p):
        assert_cash_or_bank(db, p.ledgerId)
        total = sum((q(l.amount * rate_of(db, l.exchangeRateId)) for l in p.lines), ZERO)
        return {"date": p.date, "ledgerId": p.ledgerId, "narration": p.narration or "", "totalAmount": total}

    def detail_values(self, db, p):
        return [{"ledgerId": l.ledgerId, "amount": q(l.amount), "exchangeRateId": l.exchangeRateId,
                 "chequeNo": l.chequeNo or "", "chequeDate": l.chequeDate or p.date, "Vehicle": l.vehicleId or 0,
                 "extra1": "", "extra2": ""} for l in p.lines]

    def validate(self, db, p, values, details, master_id=None):
        gl.ensure_ledgers_exist(db, [l.ledgerId for l in p.lines])

    def allocations(self, db, p):
        return _party_allocations(db, p.lines, lambda l: l.amount)

    def party_side(self):
        return "Dr" if self.party_dr else "Cr"

    def apply(self, db, master, details, ref: VoucherRef, allocations: AllocationMap):
        entries = []
        total = ZERO
        for det in details:
            base = q(d(det.amount) * rate_of(db, det.exchangeRateId))
            total += base
            pk = det.__mapper__.primary_key[0].key
            kw = {"detailsId": getattr(det, pk), "chequeNo": det.chequeNo, "chequeDate": det.chequeDate}
            entries.append(dr(det.ledgerId, base, **kw) if self.party_dr else cr(det.ledgerId, base, **kw))
        entries.append(cr(master.ledgerId, total) if self.party_dr else dr(master.ledgerId, total))
        gl.post(db, ref, entries)
        for ledger_id, allocs in allocations.items():
            party_balance.record(db, ledger_id=ledger_id, side=self.party_side(), ref=ref, allocations=allocs,
                                 narration=master.narration or "")


class PaymentVoucherService(_CashVoucher):
    master, detail, detail_fk = m.PaymentMaster, m.PaymentDetails, "paymentMasterId"
    type_of_voucher, label, party_dr = TypeOfVoucher.PAYMENT, "Payment voucher", True


class ReceiptVoucherService(_CashVoucher):
    master, detail, detail_fk = m.ReceiptMaster, m.ReceiptDetails, "receiptMasterId"
    type_of_voucher, label, party_dr = TypeOfVoucher.RECEIPT, "Receipt voucher", False


# ------------------------------------------------------------------ journal / credit note / debit note
class _JournalLike(DocumentService):
    def master_values(self, db, p):
        total = sum((q(l.debit * rate_of(db, l.exchangeRateId)) for l in p.lines), ZERO)
        return {"date": p.date, "narration": p.narration or "", "totalAmount": total}

    def detail_values(self, db, p):
        rows = []
        for l in p.lines:
            row = {"ledgerId": l.ledgerId, "debit": q(l.debit), "credit": q(l.credit),
                   "exchangeRateId": l.exchangeRateId, "chequeNo": l.chequeNo or "",
                   "chequeDate": l.chequeDate or p.date, "extra1": "", "extra2": ""}
            if hasattr(self.detail, "Vehicle"):
                row["Vehicle"] = l.vehicleId or 0
            if hasattr(self.detail, "narration"):
                row["narration"] = l.narration or ""
            rows.append(row)
        return rows

    def validate(self, db, p, values, details, master_id=None):
        gl.ensure_ledgers_exist(db, [l.ledgerId for l in p.lines])

    def allocations(self, db, p):
        result: dict = {}
        for line in p.lines:
            ledger = get_ledger(db, line.ledgerId)
            if line.allocations and not ledger.billByBill:
                raise BusinessRuleError(f"'{ledger.ledgerName}' is not maintained bill-by-bill")
            if ledger.billByBill:
                amount = line.debit or line.credit
                side = "Dr" if line.debit > 0 else "Cr"
                # Keyed by (ledgerId, side): a journal can debit one party and credit another.
                result.setdefault((line.ledgerId, side), []).extend(
                    _allocs(line.allocations) or [Allocation("OnAccount", amount)])
        return result

    def apply(self, db, master, details, ref, allocations):
        entries = []
        for det in details:
            rate = rate_of(db, det.exchangeRateId)
            pk = det.__mapper__.primary_key[0].key
            entries.append(gl.Entry(det.ledgerId, debit=q(d(det.debit) * rate), credit=q(d(det.credit) * rate),
                                    detailsId=getattr(det, pk), chequeNo=det.chequeNo, chequeDate=det.chequeDate))
        gl.post(db, ref, entries)
        for key, allocs in allocations.items():
            ledger_id, side = key if isinstance(key, tuple) else (key, None)
            if side is None:  # loaded back from a draft: infer the side from the detail line
                det = next(x for x in details if x.ledgerId == ledger_id)
                side = "Dr" if d(det.debit) > 0 else "Cr"
            party_balance.record(db, ledger_id=ledger_id, side=side, ref=ref, allocations=allocs,
                                 narration=master.narration or "")


class JournalVoucherService(_JournalLike):
    master, detail, detail_fk = m.JournalMaster, m.JournalDetails, "journalMasterId"
    type_of_voucher, label = TypeOfVoucher.JOURNAL, "Journal voucher"


class CreditNoteService(_JournalLike):
    master, detail, detail_fk = m.CreditNoteMaster, m.CreditNoteDetails, "creditNoteMasterId"
    type_of_voucher, label = TypeOfVoucher.CREDIT_NOTE, "Credit note"


class DebitNoteService(_JournalLike):
    master, detail, detail_fk = m.DebitNoteMaster, m.DebitNoteDetails, "debitNoteMasterId"
    type_of_voucher, label = TypeOfVoucher.DEBIT_NOTE, "Debit note"


# ------------------------------------------------------------------ contra
class ContraVoucherService(DocumentService):
    master, detail, detail_fk = m.ContraMaster, m.ContraDetails, "contraMasterId"
    type_of_voucher, label = TypeOfVoucher.CONTRA, "Contra voucher"

    def master_values(self, db, p):
        assert_cash_or_bank(db, p.ledgerId)
        for line in p.lines:
            assert_cash_or_bank(db, line.ledgerId)
        total = sum((q(l.amount * rate_of(db, l.exchangeRateId)) for l in p.lines), ZERO)
        return {"date": p.date, "ledgerId": p.ledgerId, "type": p.type, "narration": p.narration or "",
                "totalAmount": total}

    def detail_values(self, db, p):
        return [{"ledgerId": l.ledgerId, "amount": q(l.amount), "exchangeRateId": l.exchangeRateId,
                 "chequeNo": l.chequeNo or "", "chequeDate": l.chequeDate or p.date, "extra1": "", "extra2": ""}
                for l in p.lines]

    def apply(self, db, master, details, ref, allocations):
        deposit = master.type == "Deposit"
        entries, total = [], ZERO
        for det in details:
            base = q(d(det.amount) * rate_of(db, det.exchangeRateId))
            total += base
            kw = {"detailsId": det.contraDetailsId, "chequeNo": det.chequeNo, "chequeDate": det.chequeDate}
            entries.append(cr(det.ledgerId, base, **kw) if deposit else dr(det.ledgerId, base, **kw))
        entries.append(dr(master.ledgerId, total) if deposit else cr(master.ledgerId, total))
        gl.post(db, ref, entries)


# ------------------------------------------------------------------ PDC payable / receivable
class _PdcService(DocumentService):
    payable: bool

    def master_values(self, db, p):
        get_ledger(db, p.ledgerId)
        assert_cash_or_bank(db, p.bankId)
        return {"date": p.date, "ledgerId": p.ledgerId, "bankId": p.bankId, "amount": q(p.amount),
                "chequeNo": p.chequeNo, "chequeDate": p.chequeDate, "narration": p.narration or ""}

    def _alloc_map(self, db, p):
        ledger = get_ledger(db, p.ledgerId)
        if p.allocations and not ledger.billByBill:
            raise BusinessRuleError(f"'{ledger.ledgerName}' is not maintained bill-by-bill")
        if not ledger.billByBill:
            return {}
        return {p.ledgerId: _allocs(p.allocations) or [Allocation("OnAccount", p.amount)]}

    def allocations(self, db, p):
        return self._alloc_map(db, p)

    def before_update(self, db, master_id):
        self._guard_cleared(db, master_id)

    def before_delete(self, db, master):
        self._guard_cleared(db, getattr(master, self.pk.key))

    def _guard_cleared(self, db, master_id):
        kind = TypeOfVoucher.PDC_PAYABLE if self.payable else TypeOfVoucher.PDC_RECEIVABLE
        if db.scalar(select(m.PDCClearanceMaster.PDCClearanceMasterId).where(
                m.PDCClearanceMaster.againstId == master_id, m.PDCClearanceMaster.type == kind)):
            raise Conflict("This cheque has a clearance entry; delete the clearance first")

    def apply(self, db, master, details, ref, allocations):
        ids = get_legacy_ids()
        amount = d(master.amount)
        kw = {"chequeNo": master.chequeNo, "chequeDate": master.chequeDate}
        if self.payable:   # supplier Dr, PDC Payable Cr
            entries = [dr(master.ledgerId, amount, **kw), cr(ids.ledger_pdc_payable, amount, **kw)]
        else:              # PDC Receivable Dr, customer Cr
            entries = [dr(ids.ledger_pdc_receivable, amount, **kw), cr(master.ledgerId, amount, **kw)]
        gl.post(db, ref, entries)
        for ledger_id, allocs in allocations.items():
            party_balance.record(db, ledger_id=ledger_id, side="Dr" if self.payable else "Cr", ref=ref,
                                 allocations=allocs, narration=master.narration or "")


class PdcPayableService(_PdcService):
    master, type_of_voucher, label, payable = m.PDCPayableMaster, TypeOfVoucher.PDC_PAYABLE, "PDC payable", True


class PdcReceivableService(_PdcService):
    master, type_of_voucher, label, payable = m.PDCReceivableMaster, TypeOfVoucher.PDC_RECEIVABLE, "PDC receivable", False


class PdcClearanceService(DocumentService):
    master, type_of_voucher, label = m.PDCClearanceMaster, TypeOfVoucher.PDC_CLEARANCE, "PDC clearance"

    def _pdc(self, db, pdc_type: str, pdc_id: int):
        model = m.PDCPayableMaster if pdc_type == TypeOfVoucher.PDC_PAYABLE else m.PDCReceivableMaster
        pdc = db.get(model, pdc_id)
        if pdc is None:
            raise NotFound(f"{pdc_type} {pdc_id} not found")
        return pdc

    def master_values(self, db, p):
        pdc = self._pdc(db, p.pdcType, p.pdcMasterId)
        if p.date < pdc.date:
            raise BusinessRuleError("A cheque cannot be cleared before it was recorded")
        return {"date": p.date, "ledgerId": pdc.ledgerId, "type": p.pdcType, "againstId": p.pdcMasterId,
                "status": p.status, "narration": p.narration or ""}

    def validate(self, db, p, values, details, master_id=None):
        stmt = select(m.PDCClearanceMaster.PDCClearanceMasterId).where(
            m.PDCClearanceMaster.againstId == p.pdcMasterId, m.PDCClearanceMaster.type == p.pdcType)
        if master_id:
            stmt = stmt.where(m.PDCClearanceMaster.PDCClearanceMasterId != master_id)
        if db.scalar(stmt):
            raise Conflict("This cheque is already cleared or bounced")

    def total_of(self, master):
        return ZERO

    def apply(self, db, master, details, ref, allocations):
        ids = get_legacy_ids()
        pdc = self._pdc(db, master.type, master.againstId)
        amount = d(pdc.amount)
        kw = {"chequeNo": pdc.chequeNo, "chequeDate": pdc.chequeDate}
        cleared = master.status == "Cleared"
        if master.type == TypeOfVoucher.PDC_PAYABLE:
            # PDC Payable Dr; bank Cr when cleared, supplier Cr (liability restored) when bounced.
            other = pdc.bankId if cleared else pdc.ledgerId
            gl.post(db, ref, [dr(ids.ledger_pdc_payable, amount, **kw), cr(other, amount, **kw)])
            side = "Cr"
        else:
            # Bank Dr when cleared, customer Dr when bounced; PDC Receivable Cr.
            other = pdc.bankId if cleared else pdc.ledgerId
            gl.post(db, ref, [dr(other, amount, **kw), cr(ids.ledger_pdc_receivable, amount, **kw)])
            side = "Dr"
        if not cleared and party_balance.is_bill_by_bill(db, pdc.ledgerId):
            # The bounced cheque re-opens what the party owes / is owed as a new bill.
            party_balance.record(db, ledger_id=pdc.ledgerId, side=side, ref=ref,
                                 allocations=[Allocation("New", amount)], narration=f"Bounced cheque {pdc.chequeNo}")


payment = PaymentVoucherService()
receipt = ReceiptVoucherService()
journal = JournalVoucherService()
credit_note = CreditNoteService()
debit_note = DebitNoteService()
contra = ContraVoucherService()
pdc_payable = PdcPayableService()
pdc_receivable = PdcReceivableService()
pdc_clearance = PdcClearanceService()
