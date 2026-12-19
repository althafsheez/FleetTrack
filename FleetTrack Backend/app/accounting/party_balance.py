"""Bill-by-bill tracking in tbl_PartyBalance.

A bill is opened by a row with referenceType "New" (or "OnAccount") whose voucherTypeId/voucherNo
are the bill itself. Settlements are "Against" rows that repeat the bill's voucherTypeId/voucherNo
and record the settling voucher in againstVoucherTypeId/againstVoucherNo. The open balance of a
bill is therefore SUM(debit - credit) grouped by (ledgerId, voucherTypeId, voucherNo).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import and_, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.accounting.ledger import VoucherRef
from app.core.exceptions import BusinessRuleError
from app.db.models import AccountLedger, PartyBalance, VoucherType, t_tbl_PartyBalance_Unposted
from app.shared.money import ZERO, d, q

NEW, AGAINST, ON_ACCOUNT = "New", "Against", "OnAccount"
Side = Literal["Dr", "Cr"]


@dataclass
class Allocation:
    referenceType: str  # New | Against | OnAccount
    amount: Decimal
    againstVoucherTypeId: int | None = None
    againstVoucherNo: str | None = None
    creditPeriod: int = 0
    contractId: int | None = None


@dataclass
class OpenBill:
    voucherTypeId: int
    voucherTypeName: str | None
    voucherNo: str
    invoiceNo: str | None
    date: datetime | None
    dueDate: datetime | None
    referenceType: str
    debit: Decimal
    credit: Decimal
    balance: Decimal  # debit-positive
    side: Side


def is_bill_by_bill(db: Session, ledger_id: int) -> bool:
    return bool(db.scalar(select(AccountLedger.billByBill).where(AccountLedger.ledgerId == ledger_id)))


def _row(ledger_id: int, side: Side, amount: Decimal, ref: VoucherRef, **cols) -> dict:
    return {
        "date": ref.date, "ledgerId": ledger_id, "debit": q(amount) if side == "Dr" else ZERO,
        "credit": q(amount) if side == "Cr" else ZERO, "financialYearId": ref.financialYearId,
        "extraDate": datetime.now(), "extra1": cols.pop("extra1", ""), "extra2": "",
        "exchangeRateId": cols.pop("exchangeRateId", 1) or 1, "contractId": cols.pop("contractId", 0) or 0,
        **cols,
    }


def open_bill_balances(db: Session, ledger_id: int) -> dict[tuple[int, str], Decimal]:
    rows = db.execute(
        select(PartyBalance.voucherTypeId, PartyBalance.voucherNo,
               func.sum(func.coalesce(PartyBalance.debit, 0) - func.coalesce(PartyBalance.credit, 0)))
        .where(PartyBalance.ledgerId == ledger_id)
        .group_by(PartyBalance.voucherTypeId, PartyBalance.voucherNo)
    )
    return {(vt, no): d(bal) for vt, no, bal in rows}


def record(
    db: Session, *, ledger_id: int, side: Side, ref: VoucherRef, allocations: list[Allocation],
    exchange_rate_id: int | None = 1, contract_id: int | None = 0, narration: str = "",
    unposted: bool = False,
) -> None:
    """Write the bill references for one party line of a voucher.

    ``side`` is the side the voucher posts the party on (a payment debits the supplier, a sales
    invoice debits the customer). New/OnAccount rows open a bill on that side; Against rows reduce
    an existing bill, which must sit on the opposite side and have enough balance left.
    """
    balances = None if unposted else open_bill_balances(db, ledger_id)
    rows = []
    for alloc in allocations:
        amount = q(alloc.amount)
        if amount <= 0:
            raise BusinessRuleError("Allocation amounts must be positive")
        if alloc.referenceType in (NEW, ON_ACCOUNT):
            rows.append(_row(
                ledger_id, side, amount, ref, voucherTypeId=ref.voucherTypeId, voucherNo=ref.voucherNo,
                invoiceNo=ref.invoiceNo, againstVoucherTypeId=0, againstVoucherNo="0", againstInvoiceNo="0",
                referenceType=alloc.referenceType, creditPeriod=alloc.creditPeriod or 0,
                exchangeRateId=exchange_rate_id, contractId=alloc.contractId or contract_id, extra1=narration,
            ))
        elif alloc.referenceType == AGAINST:
            if not (alloc.againstVoucherTypeId and alloc.againstVoucherNo):
                raise BusinessRuleError("Against allocations need againstVoucherTypeId and againstVoucherNo")
            bill = db.execute(
                select(PartyBalance.invoiceNo).where(
                    PartyBalance.ledgerId == ledger_id,
                    PartyBalance.voucherTypeId == alloc.againstVoucherTypeId,
                    PartyBalance.voucherNo == alloc.againstVoucherNo,
                    PartyBalance.referenceType.in_([NEW, ON_ACCOUNT]),
                )
            ).first()
            if bill is None:
                raise BusinessRuleError(
                    f"No open bill {alloc.againstVoucherNo} (voucher type {alloc.againstVoucherTypeId}) for ledger {ledger_id}"
                )
            if balances is not None:
                open_bal = balances.get((alloc.againstVoucherTypeId, alloc.againstVoucherNo), ZERO)
                # Settling a Cr bill needs a Dr line and vice versa.
                available = -open_bal if side == "Dr" else open_bal
                if amount - available > Decimal("0.01"):
                    raise BusinessRuleError(
                        f"Allocation of {amount} exceeds the open balance {max(available, ZERO)} of bill {bill.invoiceNo or alloc.againstVoucherNo}"
                    )
                balances[(alloc.againstVoucherTypeId, alloc.againstVoucherNo)] = open_bal + (amount if side == "Dr" else -amount)
            rows.append(_row(
                ledger_id, side, amount, ref, voucherTypeId=alloc.againstVoucherTypeId,
                voucherNo=alloc.againstVoucherNo, invoiceNo=bill.invoiceNo,
                againstVoucherTypeId=ref.voucherTypeId, againstVoucherNo=ref.voucherNo,
                againstInvoiceNo=ref.invoiceNo, referenceType=AGAINST, creditPeriod=0,
                exchangeRateId=exchange_rate_id, contractId=alloc.contractId or contract_id, extra1=narration,
            ))
        else:
            raise BusinessRuleError(f"Unknown reference type '{alloc.referenceType}'")
    if not rows:
        return
    if unposted:
        db.execute(insert(t_tbl_PartyBalance_Unposted), rows)
    else:
        db.add_all(PartyBalance(**r) for r in rows)
        db.flush()


def _voucher_filter(table, voucher_type_id: int, voucher_no: str):
    c = table.c if hasattr(table, "c") else table
    return or_(
        and_(c.voucherTypeId == voucher_type_id, c.voucherNo == voucher_no, c.referenceType.in_([NEW, ON_ACCOUNT])),
        and_(c.againstVoucherTypeId == voucher_type_id, c.againstVoucherNo == voucher_no),
    )


def remove(db: Session, voucher_type_id: int, voucher_no: str, *, force: bool = False) -> None:
    """Delete every reference a voucher wrote. Refuses while other vouchers still settle its bills."""
    if not force:
        settled_by = db.execute(
            select(PartyBalance.againstVoucherTypeId, PartyBalance.againstVoucherNo).where(
                PartyBalance.voucherTypeId == voucher_type_id, PartyBalance.voucherNo == voucher_no,
                PartyBalance.referenceType == AGAINST,
            )
        ).all()
        if settled_by:
            refs = ", ".join(sorted({f"{vt}/{no}" for vt, no in settled_by}))
            raise BusinessRuleError(
                "This voucher's bill has been settled by other vouchers; remove those first",
                details={"settledBy": refs},
            )
    db.execute(delete(PartyBalance).where(_voucher_filter(PartyBalance, voucher_type_id, voucher_no)))


def remove_unposted(db: Session, voucher_type_id: int, voucher_no: str) -> None:
    t = t_tbl_PartyBalance_Unposted
    db.execute(delete(t).where(_voucher_filter(t, voucher_type_id, voucher_no)))


def unposted_allocations(db: Session, voucher_type_id: int, voucher_no: str) -> list[dict]:
    t = t_tbl_PartyBalance_Unposted
    return [dict(r) for r in db.execute(select(t).where(_voucher_filter(t, voucher_type_id, voucher_no))).mappings()]


def open_bills(db: Session, ledger_id: int, *, as_of: datetime | None = None, include_settled: bool = False) -> list[OpenBill]:
    pb = PartyBalance
    stmt = (
        select(
            pb.voucherTypeId, VoucherType.voucherTypeName, pb.voucherNo,
            func.max(pb.invoiceNo).label("invoiceNo"),
            func.min(pb.date).label("date"),
            func.max(pb.creditPeriod).label("creditPeriod"),
            func.max(pb.referenceType).label("referenceType"),
            func.sum(func.coalesce(pb.debit, 0)).label("debit"),
            func.sum(func.coalesce(pb.credit, 0)).label("credit"),
        )
        .join(VoucherType, VoucherType.voucherTypeId == pb.voucherTypeId, isouter=True)
        .where(pb.ledgerId == ledger_id)
        .group_by(pb.voucherTypeId, VoucherType.voucherTypeName, pb.voucherNo)
        .order_by(func.min(pb.date), pb.voucherNo)
    )
    if as_of is not None:
        stmt = stmt.where(pb.date <= as_of)
    bills = []
    for r in db.execute(stmt):
        bal = d(r.debit) - d(r.credit)
        if not include_settled and abs(bal) < Decimal("0.00001"):
            continue
        due = r.date + timedelta(days=int(r.creditPeriod or 0)) if r.date else None
        bills.append(OpenBill(
            voucherTypeId=r.voucherTypeId, voucherTypeName=r.voucherTypeName, voucherNo=r.voucherNo,
            invoiceNo=r.invoiceNo, date=r.date, dueDate=due,
            referenceType=ON_ACCOUNT if r.referenceType == ON_ACCOUNT else NEW,
            debit=d(r.debit), credit=d(r.credit), balance=bal, side="Dr" if bal >= 0 else "Cr",
        ))
    return bills
