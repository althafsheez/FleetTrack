"""Stock movements in tbl_StockPosting. Quantities are stored in the product's base unit."""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.accounting.ledger import VoucherRef
from app.core.exceptions import BusinessRuleError, NotFound
from app.db.models import Product, Settings, StockPosting, UnitConvertion
from app.shared.money import ZERO, d, q


@dataclass
class StockLine:
    productId: int
    qty: Decimal               # in ``unitId``
    rate: Decimal              # per ``unitId``
    inward: bool
    unitId: int | None = None
    batchId: int | None = None
    godownId: int | None = None
    rackId: int | None = None
    againstVoucherTypeId: int = 0
    againstVoucherNo: str = "0"
    againstInvoiceNo: str = "0"


def conversion_rate(db: Session, product: Product, unit_id: int | None) -> Decimal:
    """How many ``unit_id`` make one base unit (tbl_UnitConvertion.conversionRate)."""
    if not unit_id or unit_id == product.unitId:
        return Decimal("1")
    rate = db.scalar(select(UnitConvertion.conversionRate).where(
        UnitConvertion.productId == product.productId, UnitConvertion.unitId == unit_id))
    if not rate:
        raise BusinessRuleError(f"Unit {unit_id} is not configured for product '{product.productName}'")
    return d(rate)


def negative_stock_policy(db: Session) -> str:
    value = db.scalar(select(Settings.status).where(Settings.settingsName == "NegativeStockStatus"))
    return (value or "Ignore").strip().lower()


def on_hand(db: Session, product_id: int, *, godown_id: int | None = None, batch_id: int | None = None,
            upto: datetime | None = None) -> Decimal:
    stmt = select(func.coalesce(func.sum(StockPosting.inwardQty), 0) - func.coalesce(func.sum(StockPosting.outwardQty), 0)).where(
        StockPosting.productId == product_id)
    if godown_id:
        stmt = stmt.where(StockPosting.godownId == godown_id)
    if batch_id:
        stmt = stmt.where(StockPosting.batchId == batch_id)
    if upto is not None:
        stmt = stmt.where(StockPosting.date <= upto)
    return d(db.scalar(stmt))


def post(db: Session, ref: VoucherRef, lines: Iterable[StockLine]) -> list[StockPosting]:
    policy = negative_stock_policy(db)
    rows = []
    now = datetime.now()
    for line in lines:
        product = db.get(Product, line.productId)
        if product is None:
            raise NotFound(f"Product {line.productId} not found")
        if product.isInventoryItem is False:
            continue
        factor = conversion_rate(db, product, line.unitId)
        base_qty = q(d(line.qty) / factor)
        base_rate = q(d(line.rate) * factor)
        if not line.inward and policy == "block":
            available = on_hand(db, product.productId, godown_id=line.godownId, batch_id=line.batchId)
            if base_qty - available > Decimal("0.00001"):
                raise BusinessRuleError(
                    f"Insufficient stock for '{product.productName}': {available} on hand, {base_qty} required"
                )
        rows.append(StockPosting(
            date=ref.date, voucherTypeId=ref.voucherTypeId, voucherNo=ref.voucherNo, invoiceNo=ref.invoiceNo,
            productId=product.productId, batchId=line.batchId or 0, unitId=product.unitId,
            godownId=line.godownId or product.godownId or 0, rackId=line.rackId or product.rackId or 0,
            againstVoucherTypeId=line.againstVoucherTypeId, againstVoucherNo=line.againstVoucherNo,
            againstInvoiceNo=line.againstInvoiceNo,
            inwardQty=base_qty if line.inward else ZERO, outwardQty=ZERO if line.inward else base_qty,
            rate=base_rate, financialYearId=ref.financialYearId, extraDate=now, extra1="", extra2="",
        ))
    db.add_all(rows)
    db.flush()
    return rows


def remove(db: Session, voucher_type_id: int, voucher_no: str) -> None:
    db.execute(delete(StockPosting).where(
        StockPosting.voucherTypeId == voucher_type_id, StockPosting.voucherNo == voucher_no))
