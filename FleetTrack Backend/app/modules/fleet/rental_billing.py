"""Rental invoices for weekly, monthly and lease contracts.

The schedule lives on VT_ContractMaster: NextInvStDate is when the next invoice is due and
LastInvoiceDate is where the previous billed period ended (in-arrears contracts). An invoice is a
draft Sales Invoice (voucher type LEGACY_VOUCHER_RENTAL_INVOICE) built from the contract's charges,
so posting, tax and bill-wise balances follow the normal sales invoice rules.

Rules (from the FleetTrack rental-billing tests):
- PaymentType 2 = weekly, 3 = monthly (lease contracts are stored as monthly); daily is not billed here.
- Advance (IsAdvanceInvoice) monthly: the invoice on NextInvStDate covers the month starting that day.
- In arrears: the invoice on NextInvStDate covers LastInvoiceDate .. NextInvStDate - 1 day.
- BillingType 1 = month end (calendar months), 2 = date to date.
- DiscountType 1 = percentage of the rate, 2 = fixed amount.
- A first, shorter month-end period is pro-rated by days (quantity = days / days in that month).
"""
from calendar import monthrange
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Query, status
from pydantic import Field
from sqlalchemy import func, or_, select, update

from app.accounting.trade import compute
from app.accounting.voucher_types import get_voucher_type
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.sales.schemas import SalesInvoiceIn, SalesLineIn
from app.modules.sales.services import sales_invoice
from app.shared.deps import (CurrentUser, CurrentUserDep, DbSession, financial_year_for_date,
                             require_privilege_by_method)
from app.shared.documents_api import serialize
from app.shared.schemas import APIModel

router = APIRouter(tags=["Fleet: Rental invoices"], dependencies=[require_privilege_by_method("frmSalesInvoice")])

CONTRACT = m.VtContractMaster.__table__
ASSIGNMENT = m.VtContractVehicleMaster.__table__
VEHICLE = m.VtVehVehicleMaster.__table__
WEEKLY, MONTHLY = 2, 3
MONTH_END, DATE_TO_DATE = 1, 2
CHARGES = [  # contract column -> sales item type name (tbl_SalesDetailItemType.ItemTypeName)
    ("Rate", "Rental Rate"),
    ("DriverCharges", "Rental Driver Charges"),
    ("AddDriverCharges", "Rental Additional Driver Charges"),
    ("CDW", "Rental CDW"),
    ("PAI", "Rental PAI"),
]


class RentalInvoiceSettings(APIModel):
    salesAccountId: int = Field(gt=0)
    exchangeRateId: int = Field(1, gt=0)
    creditPeriod: int = Field(0, ge=0, le=3650)
    lpoNo: str | None = Field(None, max_length=200)
    asOfDate: datetime | None = None


class DueRow(APIModel):
    contractId: int
    contractRefNo: str
    customerId: int | None = None
    customerName: str | None = None
    contractType: int
    paymentType: int
    billingType: int | None = None
    nextInvoiceDate: datetime


class PreviewLine(APIModel):
    itemTypeId: int
    itemTypeName: str
    vehicleId: int
    description: str
    quantity: Decimal
    unitId: int
    rate: Decimal
    taxId: int
    taxAmount: Decimal
    amount: Decimal


class Preview(APIModel):
    contractId: int
    contractRefNo: str
    invoiceDate: datetime
    periodStart: datetime
    periodEnd: datetime
    nextInvoiceDate: datetime
    taxAmount: Decimal
    totalAmount: Decimal
    grandTotal: Decimal
    narration: str
    lines: list[PreviewLine]


class RegisterRow(APIModel):
    salesMasterId: int
    invoiceType: str
    voucherTypeId: int
    voucherNo: str | None = None
    invoiceNo: str | None = None
    invoiceDate: datetime | None = None
    customerName: str | None = None
    contractId: int | None = None
    contractRefNo: str | None = None
    vehicleNos: str | None = None
    grandTotal: Decimal
    isPosted: bool | None = None


class RegisterPage(APIModel):
    items: list[RegisterRow]
    total: int
    offset: int
    limit: int


# ------------------------------------------------------------------ dates
def add_month(value: datetime) -> datetime:
    year, month = (value.year + 1, 1) if value.month == 12 else (value.year, value.month + 1)
    return value.replace(year=year, month=month, day=min(value.day, monthrange(year, month)[1]))


def _day(value: datetime) -> datetime:
    return datetime(value.year, value.month, value.day)


def schedule(contract: dict, *, initial: bool = False) -> tuple[datetime, datetime, datetime, datetime]:
    """(period start, period end, invoice date, next invoice date) of the contract's next invoice."""
    require_billable(contract)
    next_date = contract["NextInvStDate"] or contract["ContractStartDate"]
    if contract["PaymentType"] == MONTHLY and contract["IsAdvanceInvoice"]:
        start = _day(contract["ContractStartDate"] if initial else next_date)
        following = add_month(start)
        return start, following - timedelta(days=1), start, following
    start = _day(contract["LastInvoiceDate"] or contract["ContractStartDate"])
    invoice_date = _day(next_date)
    if invoice_date <= start:
        raise BusinessRuleError("The contract's next invoice date is not after its last billed date")
    following = invoice_date + timedelta(days=7) if contract["PaymentType"] == WEEKLY else add_month(invoice_date)
    return start, invoice_date - timedelta(days=1), invoice_date, following


def require_billable(contract: dict) -> None:
    if contract["PaymentType"] not in (WEEKLY, MONTHLY):
        raise BusinessRuleError("Only weekly, monthly and lease contracts are billed with rental invoices")
    if contract["Status"] != get_legacy_ids().contract_status_open:
        raise BusinessRuleError("The contract is not open")


def _quantity(contract: dict, start: datetime, end: datetime) -> Decimal:
    if contract["PaymentType"] == MONTHLY and contract.get("BillingType") == MONTH_END and not contract["IsAdvanceInvoice"]:
        days = (end - start).days + 1
        in_month = monthrange(start.year, start.month)[1]
        if days < in_month:
            return (Decimal(days) / Decimal(in_month)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return Decimal("1")


def _discounted_rate(contract: dict) -> Decimal:
    rate, discount = Decimal(contract["Rate"] or 0), Decimal(contract["Discount"] or 0)
    if not discount:
        return rate
    if contract["DiscountType"] == 1:
        return (rate * (Decimal(100) - discount) / Decimal(100)).quantize(Decimal("0.01"))
    return max(rate - discount, Decimal(0))


# ------------------------------------------------------------------ data access
def get_contract(db, contract_id: int) -> dict:
    row = db.execute(select(CONTRACT).where(CONTRACT.c.ContractId == contract_id)).mappings().first()
    if row is None:
        raise NotFound("Contract not found")
    return dict(row)


def current_vehicle(db, contract: dict) -> tuple[int, str | None]:
    row = db.execute(select(ASSIGNMENT.c.VehicleId).where(ASSIGNMENT.c.ContractId == contract["ContractId"])
                     .order_by(ASSIGNMENT.c.Id.desc()).limit(1)).first()
    vehicle_id = row.VehicleId if row else contract["VehicleId"]
    plate = db.scalar(select(VEHICLE.c.PlateNo).where(VEHICLE.c.VehicleId == vehicle_id)) if vehicle_id else None
    return int(vehicle_id or 0), plate


def _item_type(db, name: str):
    it = m.SalesDetailItemType
    row = db.scalar(select(it).where(func.lower(it.ItemTypeName) == name.lower()))
    if row is None:
        raise BusinessRuleError(f"Sales item type '{name}' is not set up (tbl_SalesDetailItemType)")
    return row


def _rental_invoices(db, contract_id: int):
    s = m.SalesMaster
    return db.scalars(select(s).where(s.contractId == contract_id,
                                      s.voucherTypeId == get_legacy_ids().voucher_rental_invoice)
                      .order_by(s.date.desc(), s.salesMasterId.desc())).all()


# ------------------------------------------------------------------ build
def build(db, contract: dict, settings: RentalInvoiceSettings, *, initial: bool = False):
    start, end, invoice_date, next_date = schedule(contract, initial=initial)
    if not initial:
        as_of = _day(settings.asOfDate or datetime.now())
        if invoice_date > as_of:
            raise BusinessRuleError(f"The next invoice is due on {invoice_date:%Y-%m-%d}")
    vehicle_id, plate = current_vehicle(db, contract)
    qty = _quantity(contract, start, end)
    period = f"{start:%d/%m/%Y} to {end:%d/%m/%Y}"
    ref = contract["ContractRefNo"] or contract["RTACode"]
    lines, names = [], {}
    for column, item_name in CHARGES:
        rate = _discounted_rate(contract) if column == "Rate" else Decimal(contract[column] or 0)
        if rate <= 0:
            continue
        item = _item_type(db, item_name)
        names[item.ItemType] = item.ItemTypeName
        lines.append(SalesLineIn(itemTypeId=item.ItemType, vehicleId=vehicle_id or None, qty=qty, rate=rate, unitId=1,
                                 taxId=item.TaxId or get_legacy_ids().tax_none,
                                 description=f"{item.ItemTypeName} {period}"))
    if not lines:
        raise BusinessRuleError("The contract has no charges to invoice")
    payload = SalesInvoiceIn(
        voucherTypeId=get_legacy_ids().voucher_rental_invoice, date=invoice_date, ledgerId=contract["CustomerId"],
        salesAccount=settings.salesAccountId, employeeId=contract.get("SalesPersonId"), creditPeriod=settings.creditPeriod,
        exchangeRateId=settings.exchangeRateId, lpoNo=settings.lpoNo, contractId=contract["ContractId"],
        contractRefNo=ref, vehicleNos=plate, narration=f"Rental {ref} for {period}", post=False, lines=lines,
    )
    return payload, start, end, next_date, names


def preview(db, contract_id: int, settings: RentalInvoiceSettings, *, initial: bool = False) -> dict:
    contract = get_contract(db, contract_id)
    payload, start, end, next_date, names = build(db, contract, settings, initial=initial)
    vt = get_voucher_type(db, payload.voucherTypeId)
    totals = compute(db, payload.lines, tax_applicable=bool(vt.isTaxApplicable))
    return {
        "contractId": contract_id, "contractRefNo": payload.contractRefNo, "invoiceDate": payload.date,
        "periodStart": start, "periodEnd": end, "nextInvoiceDate": next_date, "taxAmount": totals.taxAmount,
        "totalAmount": totals.totalAmount, "grandTotal": totals.grandTotal, "narration": payload.narration,
        "lines": [{"itemTypeId": l.itemTypeId, "itemTypeName": names[l.itemTypeId], "vehicleId": l.vehicleId or 0,
                   "description": l.description, "quantity": l.qty, "unitId": l.unitId, "rate": l.rate,
                   "taxId": c["taxId"], "taxAmount": c["taxAmount"], "amount": c["amount"]}
                  for l, c in zip(payload.lines, totals.lines)],
    }


def create(db, contract_id: int, settings: RentalInvoiceSettings, user: CurrentUser, *, initial: bool = False):
    contract = get_contract(db, contract_id)
    payload, start, end, next_date, _ = build(db, contract, settings, initial=initial)
    if any(_day(inv.date) == payload.date for inv in _rental_invoices(db, contract_id)):
        raise Conflict(f"A rental invoice dated {payload.date:%Y-%m-%d} already exists for this contract")
    db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(
        NextInvStDate=next_date, LastInvoiceDate=payload.date if not contract["IsAdvanceInvoice"] else payload.date,
        RentalInvoiced=True))
    fy = financial_year_for_date(db, payload.date)
    return sales_invoice.create(db, payload, user, fy)  # commits the schedule change with the invoice


def create_initial_invoice(db, contract_id: int, settings, created_by: int):
    """Called by contract creation for advance monthly/lease contracts."""
    settings = RentalInvoiceSettings(**(settings.model_dump() if hasattr(settings, "model_dump") else dict(settings)))
    user = CurrentUser(userId=int(created_by), userName="", roleId=None)
    loaded = create(db, contract_id, settings, user, initial=True)
    return {"salesMasterId": loaded.master.salesMasterId, "invoiceNo": loaded.master.invoiceNo}


def delete(db, contract_id: int, sales_master_id: int, user: CurrentUser) -> None:
    contract = get_contract(db, contract_id)
    invoices = _rental_invoices(db, contract_id)
    target = next((inv for inv in invoices if inv.salesMasterId == sales_master_id), None)
    if target is None:
        raise NotFound("Rental invoice not found for this contract")
    if invoices[0].salesMasterId != sales_master_id:
        raise Conflict("Only the latest rental invoice of a contract can be deleted")
    if target.isPosted:
        raise Conflict("The rental invoice is posted; unpost it first")
    previous = invoices[1] if len(invoices) > 1 else None
    restore = {"NextInvStDate": _day(target.date), "RentalInvoiced": previous is not None}
    if contract["IsAdvanceInvoice"]:
        restore["LastInvoiceDate"] = _day(previous.date) if previous else None
    else:
        restore["LastInvoiceDate"] = _day(previous.date) if previous else contract["ContractStartDate"]
    db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(**restore))
    sales_invoice.delete(db, sales_master_id, user)  # commits


# ------------------------------------------------------------------ endpoints
@router.get("/rental-invoices/due", response_model=list[DueRow], summary="Contracts with a rental invoice due")
def due(db: DbSession, asOfDate: datetime | None = None):
    as_of = _day(asOfDate or datetime.now()) + timedelta(days=1) - timedelta(microseconds=1)
    led = m.AccountLedger
    rows = db.execute(
        select(CONTRACT.c.ContractId, CONTRACT.c.ContractRefNo, CONTRACT.c.CustomerId, CONTRACT.c.CustomerName,
               CONTRACT.c.ContractType, CONTRACT.c.PaymentType, CONTRACT.c.BillingType, CONTRACT.c.NextInvStDate,
               led.ledgerName)
        .join(led, led.ledgerId == CONTRACT.c.CustomerId, isouter=True)
        .where(CONTRACT.c.Status == get_legacy_ids().contract_status_open, CONTRACT.c.PaymentType.in_([WEEKLY, MONTHLY]),
               CONTRACT.c.NextInvStDate.is_not(None), CONTRACT.c.NextInvStDate <= as_of)
        .order_by(CONTRACT.c.NextInvStDate, CONTRACT.c.ContractId)
    ).mappings()
    return [{"contractId": r["ContractId"], "contractRefNo": r["ContractRefNo"], "customerId": r["CustomerId"],
             "customerName": r["ledgerName"] or r["CustomerName"], "contractType": r["ContractType"],
             "paymentType": r["PaymentType"], "billingType": r["BillingType"], "nextInvoiceDate": r["NextInvStDate"]}
            for r in rows]


@router.post("/contracts/{contract_id}/rental-invoices/preview", response_model=Preview)
def preview_endpoint(contract_id: int, body: RentalInvoiceSettings, db: DbSession):
    return preview(db, contract_id, body)


@router.post("/contracts/{contract_id}/rental-invoices", status_code=status.HTTP_201_CREATED,
             summary="Create the next rental invoice (draft sales invoice)")
def create_endpoint(contract_id: int, body: RentalInvoiceSettings, db: DbSession, user: CurrentUserDep):
    return serialize(db, sales_invoice, create(db, contract_id, body, user))


@router.delete("/contracts/{contract_id}/rental-invoices/{sales_master_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete the latest draft rental invoice and restore the schedule")
def delete_endpoint(contract_id: int, sales_master_id: int, db: DbSession, user: CurrentUserDep):
    delete(db, contract_id, sales_master_id, user)


def invoice_type(voucher_type_id: int) -> str:
    ids = get_legacy_ids()
    return {ids.voucher_rental_invoice: "rental", ids.voucher_salik_invoice: "salik",
            ids.voucher_fine_invoice: "fine"}.get(voucher_type_id, "misc")


@router.get("/rental-invoices/register", response_model=RegisterPage, summary="Sales invoice register for the rental screens")
def register(db: DbSession, q: str | None = None, invoiceType: str | None = None, posted: bool | None = None,
             offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=200)):
    ids = get_legacy_ids()
    s = m.SalesMaster
    stmt = select(s)
    kinds = {"rental": ids.voucher_rental_invoice, "salik": ids.voucher_salik_invoice, "fine": ids.voucher_fine_invoice}
    if invoiceType in kinds:
        stmt = stmt.where(s.voucherTypeId == kinds[invoiceType])
    if posted is not None:
        stmt = stmt.where(s.isPosted == posted)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(s.invoiceNo.ilike(like), s.contractRefNo.ilike(like), s.customerName.ilike(like),
                              s.vehicleNos.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(s.date.desc(), s.salesMasterId.desc()).offset(offset).limit(limit)).all()
    return {"total": total, "offset": offset, "limit": limit, "items": [
        {"salesMasterId": r.salesMasterId, "invoiceType": invoice_type(r.voucherTypeId), "voucherTypeId": r.voucherTypeId,
         "voucherNo": r.voucherNo, "invoiceNo": r.invoiceNo, "invoiceDate": r.date, "customerName": r.customerName,
         "contractId": r.contractId or None, "contractRefNo": r.contractRefNo, "vehicleNos": r.vehicleNos,
         "grandTotal": r.grandTotal or 0, "isPosted": r.isPosted} for r in rows]}


@router.get("/lookups/sales-accounts", summary="Income ledgers a rental invoice can be credited to")
def sales_accounts(db: DbSession):
    g = m.AccountGroup
    income = [gid for gid, nature in db.execute(select(g.accountGroupId, g.nature)) if (nature or "").lower() == "income"]
    led = m.AccountLedger
    rows = db.execute(select(led.ledgerId, led.ledgerName).where(led.accountGroupId.in_(income or [-1]))
                      .order_by(led.ledgerName))
    return [{"id": lid, "name": name} for lid, name in rows]
