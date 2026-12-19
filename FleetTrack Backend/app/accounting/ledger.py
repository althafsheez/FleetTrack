"""Double-entry postings into tbl_LedgerPosting. Every report reads from this table."""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleError, NotFound
from app.db.models import AccountLedger, BankReconciliation, LedgerPosting
from app.shared.money import ZERO, d, q

TOLERANCE = Decimal("0.01")


@dataclass
class Entry:
    ledgerId: int
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    detailsId: int = 0
    chequeNo: str = ""
    chequeDate: datetime | None = None
    narration: str = ""


@dataclass(frozen=True)
class VoucherRef:
    voucherTypeId: int
    voucherNo: str
    invoiceNo: str
    date: datetime
    financialYearId: int


def dr(ledger_id: int, amount, **kw) -> Entry:
    return Entry(ledger_id, debit=q(amount), **kw)


def cr(ledger_id: int, amount, **kw) -> Entry:
    return Entry(ledger_id, credit=q(amount), **kw)


def ensure_ledgers_exist(db: Session, ledger_ids: Iterable[int]) -> None:
    wanted = {i for i in ledger_ids if i}
    if not wanted:
        return
    found = set(db.scalars(select(AccountLedger.ledgerId).where(AccountLedger.ledgerId.in_(wanted))))
    missing = sorted(wanted - found)
    if missing:
        raise NotFound(f"Account ledger(s) not found: {', '.join(map(str, missing))}")


def post(db: Session, ref: VoucherRef, entries: Iterable[Entry], *, require_balanced: bool = True) -> list[LedgerPosting]:
    lines = [e for e in entries if d(e.debit) or d(e.credit)]
    for e in lines:
        if d(e.debit) < 0 or d(e.credit) < 0:
            # A negative amount is really a posting on the other side.
            net = d(e.debit) - d(e.credit)
            e.debit, e.credit = (net, ZERO) if net > 0 else (ZERO, -net)
    total_dr = sum((d(e.debit) for e in lines), ZERO)
    total_cr = sum((d(e.credit) for e in lines), ZERO)
    if require_balanced and abs(total_dr - total_cr) > TOLERANCE:
        raise BusinessRuleError(
            "Voucher does not balance", details={"debit": str(total_dr), "credit": str(total_cr)}
        )
    ensure_ledgers_exist(db, (e.ledgerId for e in lines))
    now = datetime.now()
    rows = [
        LedgerPosting(
            date=ref.date, voucherTypeId=ref.voucherTypeId, voucherNo=ref.voucherNo,
            invoiceNo=ref.invoiceNo, ledgerId=e.ledgerId, debit=q(e.debit), credit=q(e.credit),
            detailsId=e.detailsId or 0, yearId=ref.financialYearId, chequeNo=e.chequeNo or "",
            chequeDate=e.chequeDate or ref.date, extraDate=now, extra1=e.narration or "", extra2="",
        )
        for e in lines
    ]
    db.add_all(rows)
    db.flush()
    return rows


def remove(db: Session, voucher_type_id: int, voucher_no: str) -> int:
    ids = list(db.scalars(select(LedgerPosting.ledgerPostingId).where(
        LedgerPosting.voucherTypeId == voucher_type_id, LedgerPosting.voucherNo == voucher_no)))
    if not ids:
        return 0
    db.execute(delete(BankReconciliation).where(BankReconciliation.ledgerPostingId.in_(ids)))
    db.execute(delete(LedgerPosting).where(LedgerPosting.ledgerPostingId.in_(ids)))
    return len(ids)


def balance(db: Session, ledger_id: int, *, upto: datetime | None = None, financial_year_id: int | None = None) -> Decimal:
    """Debit-positive balance of a ledger."""
    stmt = select(func.coalesce(func.sum(LedgerPosting.debit), 0) - func.coalesce(func.sum(LedgerPosting.credit), 0)).where(
        LedgerPosting.ledgerId == ledger_id)
    if upto is not None:
        stmt = stmt.where(LedgerPosting.date <= upto)
    if financial_year_id is not None:
        stmt = stmt.where(LedgerPosting.yearId == financial_year_id)
    return d(db.scalar(stmt))
