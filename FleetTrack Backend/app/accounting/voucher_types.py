"""Voucher types (tbl_VoucherType). Every transaction is tied to one; the desktop app lets users
define several per kind (e.g. "Cash Payment", "Bank Payment") distinguished by typeOfVoucher."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleError, NotFound
from app.db.models import VoucherType


class TypeOfVoucher:
    OPENING_BALANCE = "Opening Balance"
    OPENING_STOCK = "Opening Stock"
    JOURNAL = "Journal Voucher"
    PAYMENT = "Payment Voucher"
    RECEIPT = "Receipt Voucher"
    CONTRA = "Contra Voucher"
    PDC_PAYABLE = "PDC Payable"
    PDC_RECEIVABLE = "PDC Receivable"
    PDC_CLEARANCE = "PDC Clearance"
    CREDIT_NOTE = "Credit Note"
    DEBIT_NOTE = "Debit Note"
    SALES_INVOICE = "Sales Invoice"
    SALES_RETURN = "Sales Return"
    SALES_QUOTATION = "Sales Quotation"
    DELIVERY_NOTE = "Delivery Note"
    PURCHASE_INVOICE = "Purchase Invoice"
    PURCHASE_ORDER = "Purchase Order"
    STOCK_JOURNAL = "Stock Journal"
    PHYSICAL_STOCK = "Physical Stock"
    ADVANCE_PAYMENT = "Advance Payment"
    MONTHLY_SALARY = "Monthly Salary Voucher"
    DAILY_SALARY = "Daily Salary Voucher"


def get_voucher_type(db: Session, voucher_type_id: int, expected: str | None = None) -> VoucherType:
    vt = db.get(VoucherType, voucher_type_id)
    if vt is None:
        raise NotFound(f"Voucher type {voucher_type_id} not found")
    if expected and (vt.typeOfVoucher or "").strip().lower() != expected.lower():
        raise BusinessRuleError(
            f"Voucher type {voucher_type_id} is a '{vt.typeOfVoucher}', not a '{expected}'"
        )
    if vt.isActive is False:
        raise BusinessRuleError(f"Voucher type '{vt.voucherTypeName}' is inactive")
    return vt


def voucher_types_of(db: Session, type_of_voucher: str) -> list[VoucherType]:
    return list(db.scalars(
        select(VoucherType)
        .where(func.lower(VoucherType.typeOfVoucher) == type_of_voucher.lower())
        .order_by(VoucherType.voucherTypeId)
    ))


def default_voucher_type_id(db: Session, type_of_voucher: str) -> int:
    types = voucher_types_of(db, type_of_voucher)
    if not types:
        raise BusinessRuleError(f"No voucher type of kind '{type_of_voucher}' is configured")
    default = next((t for t in types if t.isDefault), types[0])
    return default.voucherTypeId


def is_automatic(vt: VoucherType) -> bool:
    return (vt.methodOfVoucherNumbering or "Automatic").strip().lower().startswith("auto")
