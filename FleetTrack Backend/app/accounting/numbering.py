"""Voucher numbering: the next serial per voucher type, formatted with the prefix/suffix rules in
tbl_SuffixPrefix (the desktop app's VoucherNumberAutomaicGeneration + GetSuffixPrefixDetails)."""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.accounting.voucher_types import is_automatic
from app.core.exceptions import BusinessRuleError, Conflict
from app.db.models import SuffixPrefix, VoucherType


@dataclass(frozen=True)
class VoucherNumber:
    voucherNo: str
    invoiceNo: str
    suffixPrefixId: int


def lock_voucher_type(db: Session, voucher_type_id: int) -> None:
    """Serialise numbering per voucher type for the rest of the transaction (SQL Server only)."""
    if db.get_bind().dialect.name == "mssql":
        db.execute(
            text("EXEC sp_getapplock @Resource=:r, @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=10000"),
            {"r": f"balance-voucher-{voucher_type_id}"},
        )


def suffix_prefix_for(db: Session, voucher_type_id: int, on: datetime) -> SuffixPrefix | None:
    return db.scalar(
        select(SuffixPrefix)
        .where(
            SuffixPrefix.voucherTypeId == voucher_type_id,
            SuffixPrefix.fromDate <= on,
            SuffixPrefix.toDate >= on,
        )
        .order_by(SuffixPrefix.fromDate.desc())
    )


def format_invoice_no(serial: int, sp: SuffixPrefix | None) -> str:
    if sp is None:
        return str(serial)
    body = str(serial)
    if sp.prefillWithZero and sp.widthOfNumericalPart:
        body = body.zfill(sp.widthOfNumericalPart)
    return f"{sp.prefix or ''}{body}{sp.suffix or ''}"


def _max_serial(db: Session, voucher_no_col, voucher_type_col, voucher_type_id: int) -> int:
    values = db.scalars(select(voucher_no_col).where(voucher_type_col == voucher_type_id))
    best = 0
    for value in values:
        value = (value or "").strip()
        if value.isdigit():
            best = max(best, int(value))
    return best


def next_voucher_number(db: Session, model, voucher_type_id: int, on: datetime, *, lock: bool = True) -> VoucherNumber:
    if lock:
        lock_voucher_type(db, voucher_type_id)
    sp = suffix_prefix_for(db, voucher_type_id, on)
    serial = _max_serial(db, model.voucherNo, model.voucherTypeId, voucher_type_id) + 1
    if sp is not None and sp.startIndex and serial < int(sp.startIndex):
        serial = int(sp.startIndex)
    return VoucherNumber(str(serial), format_invoice_no(serial, sp), sp.suffixprefixId if sp else 0)


def assign_voucher_number(
    db: Session, model, vt: VoucherType, on: datetime, manual_no: str | None, *, exclude_pk=None
) -> VoucherNumber:
    """Automatic numbering ignores ``manual_no``; manual numbering requires a unique one."""
    if is_automatic(vt):
        return next_voucher_number(db, model, vt.voucherTypeId, on)
    if not manual_no:
        raise BusinessRuleError(f"Voucher type '{vt.voucherTypeName}' uses manual numbering; send voucherNo")
    pk = model.__mapper__.primary_key[0]
    stmt = select(pk).where(model.voucherTypeId == vt.voucherTypeId, model.voucherNo == manual_no)
    if exclude_pk is not None:
        stmt = stmt.where(pk != exclude_pk)
    if db.scalar(stmt) is not None:
        raise Conflict(f"Voucher number {manual_no} already exists for '{vt.voucherTypeName}'")
    return VoucherNumber(manual_no, manual_no, 0)
