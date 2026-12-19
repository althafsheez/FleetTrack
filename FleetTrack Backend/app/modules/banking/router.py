"""Bank reconciliation (frmBankReconciliation): match a bank ledger's postings with the bank statement.

A posting is reconciled when tbl_BankReconciliation holds its statement date. Balance as per bank =
book balance - deposits the bank has not credited yet + cheques issued that have not been presented.
"""
from datetime import datetime, timedelta

from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import delete, func, select

from app.core.exceptions import BusinessRuleError
from app.db import models as m
from app.modules.accounts.service import assert_cash_or_bank
from app.shared.deps import DbSession, require_privilege
from app.shared.money import d
from app.shared.schemas import APIModel

router = APIRouter(prefix="/bank-reconciliation", tags=["Banking: Reconciliation"])
LP, BR = m.LedgerPosting, m.BankReconciliation


class ReconcileItem(APIModel):
    ledgerPostingId: int
    statementDate: datetime | None = Field(None, description="Null un-reconciles the posting")


class ReconcileIn(APIModel):
    ledgerId: int
    items: list[ReconcileItem] = Field(min_length=1)


def _end(day: datetime) -> datetime:
    return datetime(day.year, day.month, day.day) + timedelta(days=1) - timedelta(microseconds=1)


@router.get("", dependencies=[require_privilege("frmBankReconciliation", "View")],
            summary="A bank ledger's postings with their statement dates and the reconciled bank balance")
def statement(db: DbSession, ledgerId: int, fromDate: datetime | None = None, toDate: datetime | None = None,
              status: Literal["all", "reconciled", "unreconciled"] = "all"):
    ledger = assert_cash_or_bank(db, ledgerId)
    to = _end(toDate or datetime.now())
    names = dict(db.execute(select(m.VoucherType.voucherTypeId, m.VoucherType.voucherTypeName)).all())
    stmt = select(LP, BR.statementDate).join(BR, BR.ledgerPostingId == LP.ledgerPostingId, isouter=True).where(
        LP.ledgerId == ledgerId, LP.date <= to)
    if fromDate:
        stmt = stmt.where(LP.date >= fromDate)
    if status == "reconciled":
        stmt = stmt.where(BR.statementDate.is_not(None))
    elif status == "unreconciled":
        stmt = stmt.where(BR.statementDate.is_(None))
    rows = [{"ledgerPostingId": p.ledgerPostingId, "date": p.date, "voucherType": names.get(p.voucherTypeId, ""),
             "voucherNo": p.invoiceNo or p.voucherNo, "chequeNo": p.chequeNo or "",
             "chequeDate": p.chequeDate if p.chequeNo else None, "debit": d(p.debit), "credit": d(p.credit),
             "statementDate": sdate}
            for p, sdate in db.execute(stmt.order_by(LP.date, LP.ledgerPostingId))]
    book = d(db.scalar(select(func.coalesce(func.sum(LP.debit), 0) - func.coalesce(func.sum(LP.credit), 0))
                       .where(LP.ledgerId == ledgerId, LP.date <= to)))
    uncleared = db.execute(
        select(func.coalesce(func.sum(LP.debit), 0), func.coalesce(func.sum(LP.credit), 0))
        .join(BR, BR.ledgerPostingId == LP.ledgerPostingId, isouter=True)
        .where(LP.ledgerId == ledgerId, LP.date <= to, (BR.statementDate.is_(None)) | (BR.statementDate > to))).one()
    unc_dr, unc_cr = d(uncleared[0]), d(uncleared[1])
    return {"ledgerId": ledgerId, "ledgerName": ledger.ledgerName, "asOf": to, "rows": rows,
            "bookBalance": book, "depositsNotCredited": unc_dr, "chequesNotPresented": unc_cr,
            "bankBalance": book - unc_dr + unc_cr}


@router.put("", dependencies=[require_privilege("frmBankReconciliation", "Save")],
            summary="Set or clear statement dates")
def reconcile(body: ReconcileIn, db: DbSession):
    assert_cash_or_bank(db, body.ledgerId)
    ids = [i.ledgerPostingId for i in body.items]
    owned = set(db.scalars(select(LP.ledgerPostingId).where(LP.ledgerPostingId.in_(ids), LP.ledgerId == body.ledgerId)))
    foreign = sorted(set(ids) - owned)
    if foreign:
        raise BusinessRuleError(f"Postings {foreign} do not belong to this bank ledger")
    dates = dict(db.execute(select(LP.ledgerPostingId, LP.date).where(LP.ledgerPostingId.in_(ids))).all())
    db.execute(delete(BR).where(BR.ledgerPostingId.in_(ids)))
    next_id = int(db.scalar(select(func.coalesce(func.max(BR.reconcileId), 0))) or 0)
    for item in body.items:
        if item.statementDate is None:
            continue
        if item.statementDate.date() < dates[item.ledgerPostingId].date():
            raise BusinessRuleError(f"Statement date of posting {item.ledgerPostingId} is before its voucher date")
        next_id += 1
        db.add(BR(reconcileId=next_id, ledgerPostingId=item.ledgerPostingId, statementDate=item.statementDate,
                  extraDate=datetime.now(), extra1="", extra2=""))
    db.commit()
    return {"updated": len(ids)}


