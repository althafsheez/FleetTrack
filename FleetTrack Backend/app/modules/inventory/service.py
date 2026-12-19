from datetime import datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.accounting import stock
from app.accounting.documents import DocumentService
from app.accounting.ledger import VoucherRef
from app.accounting.stock import StockLine
from app.accounting.voucher_types import TypeOfVoucher
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.shared.deps import FinancialYearCtx
from app.shared.money import ZERO, d, q
from app.shared.pagination import PageParams, paginate


# ------------------------------------------------------------------ products
def product_out(db: Session, p: m.Product, *, with_stock: bool = True) -> dict:
    out = {c.key: getattr(p, c.key) for c in p.__mapper__.column_attrs}
    group = db.get(m.ProductGroup, p.groupId) if p.groupId else None
    unit = db.get(m.Unit, p.unitId) if p.unitId else None
    out["groupName"] = group.groupName if group else None
    out["unitName"] = unit.unitName if unit else None
    if with_stock:
        out["stockOnHand"] = stock.on_hand(db, p.productId)
    rows = db.execute(select(m.UnitConvertion, m.Unit.unitName).join(m.Unit, m.Unit.unitId == m.UnitConvertion.unitId,
                                                                      isouter=True)
                      .where(m.UnitConvertion.productId == p.productId)).all()
    out["units"] = [{**{c.key: getattr(uc, c.key) for c in uc.__mapper__.column_attrs}, "unitName": name}
                    for uc, name in rows]
    return out


def list_products(db: Session, page: PageParams, *, q: str | None, group_id: int | None, active: bool | None,
                  below_reorder: bool = False) -> dict:
    stmt = select(m.Product)
    if q:
        batch_match = select(m.Batch.productId).where(m.Batch.barcode == q)
        stmt = stmt.where(or_(m.Product.productName.ilike(f"%{q}%"), m.Product.productCode.ilike(f"%{q}%"),
                              m.Product.partNo.ilike(f"%{q}%"), m.Product.productId.in_(batch_match)))
    if group_id:
        stmt = stmt.where(m.Product.groupId == group_id)
    if active is not None:
        stmt = stmt.where(m.Product.isActive == active)
    if below_reorder:
        on_hand = (select(func.coalesce(func.sum(m.StockPosting.inwardQty), 0) - func.coalesce(func.sum(m.StockPosting.outwardQty), 0))
                   .where(m.StockPosting.productId == m.Product.productId).scalar_subquery())
        stmt = stmt.where(on_hand <= m.Product.reorderLevel)
    data = paginate(db, stmt.order_by(m.Product.productName), page)
    data["items"] = [product_out(db, p) for p in data["items"]]
    return data


def _opening_ref(product: m.Product, fy: FinancialYearCtx) -> VoucherRef:
    vt = get_legacy_ids().voucher_opening_stock
    return VoucherRef(vt, str(product.productId), str(product.productId), fy.fromDate, fy.financialYearId)


def save_product(db: Session, body, fy: FinancialYearCtx, product_id: int | None = None) -> m.Product:
    for field, value in (("productCode", body.productCode), ("productName", body.productName)):
        col = getattr(m.Product, field)
        stmt = select(m.Product.productId).where(func.lower(col) == value.lower())
        if product_id:
            stmt = stmt.where(m.Product.productId != product_id)
        if db.scalar(stmt):
            raise Conflict(f"A product with {field} '{value}' already exists")
    for model, value in ((m.Unit, body.unitId), (m.ProductGroup, body.groupId)):
        if value and db.get(model, value) is None:
            raise NotFound(f"{model.__name__} {value} not found")
    if product_id:
        product = db.get(m.Product, product_id)
        if product is None:
            raise NotFound(f"Product {product_id} not found")
        moved = db.scalar(select(m.StockPosting.stockPostingId).where(
            m.StockPosting.productId == product_id,
            m.StockPosting.voucherTypeId != get_legacy_ids().voucher_opening_stock).limit(1))
        if moved and product.unitId != body.unitId:
            raise BusinessRuleError("The base unit cannot change once the product has stock movements")
    else:
        product = m.Product(extra1="", extra2="", isBom=False, isshowRemember=False)
        db.add(product)
    for key, value in body.model_dump(exclude={"units", "openingStock"}).items():
        setattr(product, key, value)
    product.isopeningstock = bool(body.openingStock)
    product.extraDate = datetime.now()
    db.flush()
    # Units: the base unit always converts at 1.
    db.execute(delete(m.UnitConvertion).where(m.UnitConvertion.productId == product.productId))
    units = {product.unitId: (1, "1")}
    for u in body.units:
        if db.get(m.Unit, u.unitId) is None:
            raise NotFound(f"Unit {u.unitId} not found")
        if u.unitId != product.unitId:
            units[u.unitId] = (u.conversionRate, u.quantities or "")
    db.add_all(m.UnitConvertion(productId=product.productId, unitId=uid, conversionRate=rate, quantities=qty,
                                extraDate=datetime.now(), extra1="", extra2="") for uid, (rate, qty) in units.items())
    db.flush()
    ref = _opening_ref(product, fy)
    stock.remove(db, ref.voucherTypeId, ref.voucherNo)
    stock.post(db, ref, [StockLine(product.productId, o.qty, o.rate, inward=True, unitId=product.unitId,
                                   batchId=o.batchId, godownId=o.godownId, rackId=o.rackId) for o in body.openingStock])
    db.commit()
    return product


def delete_product(db: Session, product_id: int) -> None:
    product = db.get(m.Product, product_id)
    if product is None:
        raise NotFound(f"Product {product_id} not found")
    opening = get_legacy_ids().voucher_opening_stock
    if db.scalar(select(m.StockPosting.stockPostingId).where(
            m.StockPosting.productId == product_id, m.StockPosting.voucherTypeId != opening).limit(1)):
        raise Conflict(f"'{product.productName}' has stock movements and cannot be deleted")
    for column in (m.PurchaseDetails.productId, m.DeliveryNoteDetails.productId, m.PriceList.productId):
        if db.scalar(select(column).where(column == product_id).limit(1)) is not None:
            raise Conflict(f"'{product.productName}' is used in {column.class_.__tablename__}")
    stock.remove(db, opening, str(product_id))
    db.execute(delete(m.UnitConvertion).where(m.UnitConvertion.productId == product_id))
    db.delete(product)
    db.commit()


def stock_by_location(db: Session, product_id: int) -> list[dict]:
    sp = m.StockPosting
    rows = db.execute(
        select(sp.godownId, m.Godown.godownName, sp.batchId, m.Batch.batchNo,
               func.sum(func.coalesce(sp.inwardQty, 0) - func.coalesce(sp.outwardQty, 0)).label("qty"))
        .join(m.Godown, m.Godown.godownId == sp.godownId, isouter=True)
        .join(m.Batch, m.Batch.batchId == sp.batchId, isouter=True)
        .where(sp.productId == product_id)
        .group_by(sp.godownId, m.Godown.godownName, sp.batchId, m.Batch.batchNo)
    ).mappings().all()
    return [dict(r) for r in rows if d(r["qty"]) != 0]


# ------------------------------------------------------------------ stock journal
class StockJournalService(DocumentService):
    master, detail, detail_fk = m.StockJournalMaster, m.StockJournalDetails, "stockJournalMasterId"
    type_of_voucher, label = TypeOfVoucher.STOCK_JOURNAL, "Stock journal"

    def master_values(self, db, p):
        return {"date": p.date, "narration": p.narration or "", "additionalCost": q(p.additionalCost),
                "exchangeRateId": 1}

    def detail_values(self, db, p):
        return [{"productId": l.productId, "vehicleId": l.vehicleId or 0, "qty": q(l.qty), "rate": q(l.rate),
                 "unitId": l.unitId, "unitConversionId": 0, "batchId": l.batchId or 0, "godownId": l.godownId or 0,
                 "rackId": l.rackId or 0, "amount": q(l.qty * l.rate),
                 "consumptionOrProduction": l.consumptionOrProduction, "extra1": "", "extra2": ""} for l in p.lines]

    def total_of(self, master):
        return d(master.additionalCost)

    def apply(self, db, master, details, ref, allocations):
        stock.post(db, ref, [StockLine(x.productId, d(x.qty), d(x.rate), inward=x.consumptionOrProduction == "Production",
                                       unitId=x.unitId, batchId=x.batchId, godownId=x.godownId, rackId=x.rackId)
                             for x in details])


# ------------------------------------------------------------------ physical stock
class PhysicalStockService(DocumentService):
    master, detail, detail_fk = m.PhysicalStockMaster, m.PhysicalStockDetails, "physicalStockMasterId"
    type_of_voucher, label = TypeOfVoucher.PHYSICAL_STOCK, "Physical stock"

    def master_values(self, db, p):
        return {"date": p.date, "narration": p.narration or "",
                "totalAmount": sum((q(l.qty * l.rate) for l in p.lines), ZERO)}

    def detail_values(self, db, p):
        return [{"productId": l.productId, "qty": q(l.qty), "rate": q(l.rate), "unitId": l.unitId,
                 "unitConversionId": 0, "batchId": l.batchId or 0, "godownId": l.godownId or 0, "rackId": l.rackId or 0,
                 "amount": q(l.qty * l.rate), "extra1": "", "extra2": ""} for l in p.lines]

    def apply(self, db, master, details, ref, allocations):
        """Post the difference between the counted quantity and the book stock on that date."""
        lines = []
        for x in details:
            product = db.get(m.Product, x.productId)
            if product is None:
                raise NotFound(f"Product {x.productId} not found")
            counted = d(x.qty) / stock.conversion_rate(db, product, x.unitId)
            book = stock.on_hand(db, x.productId, godown_id=x.godownId or None, batch_id=x.batchId or None,
                                 upto=master.date)
            diff = q(counted - book)
            if diff:
                lines.append(StockLine(x.productId, abs(diff), d(x.rate) * stock.conversion_rate(db, product, x.unitId),
                                       inward=diff > 0, unitId=product.unitId, batchId=x.batchId,
                                       godownId=x.godownId, rackId=x.rackId))
        stock.post(db, ref, lines)


stock_journal = StockJournalService()
physical_stock = PhysicalStockService()
