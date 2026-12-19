"""Contract operations after checkout: check-in and closing, the closing invoice, traffic fines,
Salik tolls and vehicle replacement.

The desktop app kept this logic in stored procedures; the rules here are written from the tables and
should be confirmed with the client:
- Check-in closes the active vehicle assignment and (by default) the contract.
- Allowed km = MileageCap when set, otherwise the tariff group's AllowedKmsPerDay x rental days;
  excess km = driven - allowed, charged at the contract's ExcessKmCharge.
- The closing invoice bills what the rental invoices have not: the whole rental for daily contracts,
  the days since the last billed period for weekly/monthly ones (pro-rated), plus excess km, an optional
  fuel charge and the contract's other charges.
- Fines and tolls are matched to the contract whose vehicle assignment covers their date/time.
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Query, status
from pydantic import Field
from sqlalchemy import func, insert, or_, select, update

from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.fleet import rental_billing as rb
from app.modules.sales.schemas import SalesInvoiceIn, SalesLineIn
from app.modules.sales.services import sales_invoice
from app.shared.deps import CurrentUserDep, DbSession, financial_year_for_date, require_privilege_by_method
from app.shared.documents_api import serialize
from app.shared.schemas import APIModel

router = APIRouter(tags=["Fleet: Contract operations"], dependencies=[require_privilege_by_method("frmVehicleContract")])
fines_router = APIRouter(prefix="/traffic-fines", tags=["Fleet: Traffic fines"],
                         dependencies=[require_privilege_by_method("frmTrafficFine")])
salik_router = APIRouter(prefix="/salik-tolls", tags=["Fleet: Salik"],
                         dependencies=[require_privilege_by_method("frmSalikTollDownload")])

CONTRACT, ASSIGNMENT, VEHICLE = rb.CONTRACT, rb.ASSIGNMENT, rb.VEHICLE
REPLACEMENT = m.VtVehVehicleReplacement.__table__
FINE, TOLL = m.TrafficFine.__table__, m.SalikToll.__table__
TARIFF = m.VtVehTariffGroupMaster.__table__
DAILY = 1


def _ids():
    return get_legacy_ids()


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _active_assignment(db, contract_id: int) -> dict | None:
    row = db.execute(select(ASSIGNMENT).where(ASSIGNMENT.c.ContractId == contract_id, ASSIGNMENT.c.DatetimeIn.is_(None))
                     .order_by(ASSIGNMENT.c.Id.desc()).limit(1)).mappings().first()
    return dict(row) if row else None


def _assignments(db, contract_id: int) -> list[dict]:
    return [dict(r) for r in db.execute(select(ASSIGNMENT).where(ASSIGNMENT.c.ContractId == contract_id)
                                        .order_by(ASSIGNMENT.c.Id)).mappings()]


def rental_days(start: datetime, end: datetime) -> int:
    """Started 24-hour periods, at least one."""
    seconds = (end - start).total_seconds()
    return max(1, int(-(-seconds // 86400)))


# ------------------------------------------------------------------ check-in
class CheckInIn(APIModel):
    DatetimeIn: datetime
    KmIn: int = Field(ge=0)
    FuelLevelIdIn: int | None = Field(None, gt=0)
    CheckedInBy: int | None = Field(None, gt=0)
    LocationIn: int | None = Field(None, gt=0)
    closeContract: bool = Field(True, description="False only returns the vehicle (e.g. before a replacement)")


class CheckInSummary(APIModel):
    contractId: int
    assignmentId: int
    vehicleId: int
    datetimeOut: datetime | None
    datetimeIn: datetime
    rentalDays: int
    kmOut: int | None
    kmIn: int
    kmDriven: int
    allowedKm: Decimal | None
    excessKm: Decimal
    excessKmCharge: Decimal
    fuelLevelOut: int | None
    fuelLevelIn: int | None
    contractClosed: bool


def allowed_km(db, contract: dict, days: int) -> Decimal | None:
    cap = Decimal(contract.get("MileageCap") or 0)
    if cap > 0:
        return cap
    vehicle = db.execute(select(VEHICLE.c.TariffGroupId).where(VEHICLE.c.VehicleId == contract["VehicleId"])).first()
    per_day = db.scalar(select(TARIFF.c.AllowedKmsPerDay).where(TARIFF.c.TariffGroupId == vehicle.TariffGroupId)) if vehicle else None
    return Decimal(per_day) * days if per_day else None


def usage(db, contract: dict) -> dict:
    """Km, days and excess across every vehicle assignment of the contract."""
    rows = _assignments(db, contract["ContractId"])
    if not rows:
        raise BusinessRuleError("The contract has no vehicle assignment")
    first, last = rows[0], rows[-1]
    out = first["DatetimeOut"] or contract["ContractStartDate"]
    back = last["DatetimeIn"] or contract["ContractActualEndDate"]
    driven = sum(max(0, (r["KmIn"] or 0) - (r["KmOut"] or 0)) for r in rows if r["KmIn"] is not None)
    days = rental_days(out, back)
    allowed = allowed_km(db, contract, days)
    excess = max(Decimal(driven) - allowed, Decimal(0)) if allowed is not None else Decimal(0)
    return {"out": out, "back": back, "days": days, "driven": driven, "allowed": allowed, "excess": excess,
            "excessCharge": _money(excess * Decimal(contract.get("ExcessKmCharge") or 0))}


@router.post("/contracts/{contract_id}/check-in", response_model=CheckInSummary,
             summary="Return the vehicle and (by default) close the contract")
def check_in(contract_id: int, body: CheckInIn, db: DbSession, user: CurrentUserDep):
    contract = rb.get_contract(db, contract_id)
    if contract["Status"] != _ids().contract_status_open:
        raise BusinessRuleError("The contract is not open")
    assignment = _active_assignment(db, contract_id)
    if assignment is None:
        raise BusinessRuleError("The vehicle has already been checked in")
    if assignment["DatetimeOut"] and body.DatetimeIn < assignment["DatetimeOut"]:
        raise BusinessRuleError("DatetimeIn cannot be before the checkout time")
    if assignment["KmOut"] is not None and body.KmIn < assignment["KmOut"]:
        raise BusinessRuleError(f"KmIn cannot be below the checkout reading ({assignment['KmOut']})")
    db.execute(update(ASSIGNMENT).where(ASSIGNMENT.c.Id == assignment["Id"]).values(
        DatetimeIn=body.DatetimeIn, DTIN=body.DatetimeIn, KmIn=body.KmIn, FuelLevelIdIn=body.FuelLevelIdIn,
        CheckedInBy=body.CheckedInBy, LocationIn=body.LocationIn or contract["ContractLocId"],
        ContractVehicleStatus=_ids().contract_vehicle_status_closed))
    db.execute(update(VEHICLE).where(VEHICLE.c.VehicleId == assignment["VehicleId"]).values(
        LatestKmRdg=body.KmIn, LastUpdatedBy=user.userId, LastUpdatedDate=datetime.now()))
    if body.closeContract:
        db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(
            Status=_ids().contract_status_closed, ContractActualEndDate=body.DatetimeIn,
            UpdatedBy=user.userId, UpdatedDate=datetime.now()))
    db.commit()
    contract = rb.get_contract(db, contract_id)
    use = usage(db, contract)
    return {"contractId": contract_id, "assignmentId": assignment["Id"], "vehicleId": assignment["VehicleId"],
            "datetimeOut": assignment["DatetimeOut"], "datetimeIn": body.DatetimeIn, "rentalDays": use["days"],
            "kmOut": assignment["KmOut"], "kmIn": body.KmIn, "kmDriven": use["driven"], "allowedKm": use["allowed"],
            "excessKm": use["excess"], "excessKmCharge": use["excessCharge"],
            "fuelLevelOut": assignment["FuelLevelIdOut"], "fuelLevelIn": body.FuelLevelIdIn,
            "contractClosed": body.closeContract}


# ------------------------------------------------------------------ closing invoice
class ClosingInvoiceIn(APIModel):
    salesAccountId: int = Field(gt=0)
    exchangeRateId: int = Field(1, gt=0)
    creditPeriod: int = Field(0, ge=0, le=3650)
    lpoNo: str | None = Field(None, max_length=200)
    fuelCharge: Decimal = Field(Decimal("0"), ge=0, description="Refuelling charge, if the vehicle came back short")
    includeExcessKm: bool = True
    includeOtherCharges: bool = True


def _closing_payload(db, contract: dict, body: ClosingInvoiceIn):
    if contract["Status"] == _ids().contract_status_open:
        raise BusinessRuleError("Check the vehicle in before raising the closing invoice")
    use = usage(db, contract)
    vehicle_id, plate = rb.current_vehicle(db, contract)
    ref = contract["ContractRefNo"] or contract["RTACode"]
    back = rb._day(use["back"])
    lines: list[SalesLineIn] = []

    def line(item_name: str, qty, rate, text: str):
        if Decimal(rate) <= 0 or Decimal(qty) <= 0:
            return
        item = rb._item_type(db, item_name)
        lines.append(SalesLineIn(itemTypeId=item.ItemType, vehicleId=vehicle_id or None, qty=qty, rate=rate, unitId=1,
                                 taxId=item.TaxId or _ids().tax_none, description=text))

    # Rent the rental invoices have not covered yet.
    if contract["PaymentType"] == DAILY:
        qty, period = Decimal(use["days"]), f"{use['days']} day(s)"
        base_rate = rb._discounted_rate(contract)
    else:
        billed_to = contract["NextInvStDate"] if contract["IsAdvanceInvoice"] else (contract["LastInvoiceDate"] or contract["ContractStartDate"])
        start = rb._day(billed_to or contract["ContractStartDate"])
        days = (back - start).days + 1 if back >= start else 0
        length = 7 if contract["PaymentType"] == rb.WEEKLY else rb.monthrange(start.year, start.month)[1]
        qty = (Decimal(days) / Decimal(length)).quantize(Decimal("0.0001")) if days else Decimal(0)
        period, base_rate = f"{start:%d/%m/%Y} to {back:%d/%m/%Y}", rb._discounted_rate(contract)
    for column, item_name in rb.CHARGES:
        rate = base_rate if column == "Rate" else Decimal(contract[column] or 0)
        line(item_name, qty, rate, f"{item_name} {period}")
    if body.includeExcessKm and use["excess"] > 0:
        line("Rental Excess KM", use["excess"], Decimal(contract["ExcessKmCharge"] or 0), f"Excess {use['excess']} km")
    if body.fuelCharge > 0:
        line("Rental Fuel Charges", 1, body.fuelCharge, "Fuel charge")
    if body.includeOtherCharges and Decimal(contract["OtherCharges"] or 0) > 0:
        line("Other Charges", 1, contract["OtherCharges"], "Other charges")
    if not lines:
        raise BusinessRuleError("Nothing is left to invoice on this contract")
    payload = SalesInvoiceIn(
        voucherTypeId=_ids().voucher_rental_invoice, date=back, ledgerId=contract["CustomerId"],
        salesAccount=body.salesAccountId, employeeId=contract.get("SalesPersonId"), creditPeriod=body.creditPeriod,
        exchangeRateId=body.exchangeRateId, lpoNo=body.lpoNo, contractId=contract["ContractId"], contractRefNo=ref,
        vehicleNos=plate, narration=f"Closing invoice {ref}", post=False, lines=lines)
    return payload, use


@router.post("/contracts/{contract_id}/closing-invoice/preview", summary="What the closing invoice would contain")
def closing_preview(contract_id: int, body: ClosingInvoiceIn, db: DbSession):
    from app.accounting.trade import compute
    from app.accounting.voucher_types import get_voucher_type
    contract = rb.get_contract(db, contract_id)
    payload, use = _closing_payload(db, contract, body)
    totals = compute(db, payload.lines, tax_applicable=bool(get_voucher_type(db, payload.voucherTypeId).isTaxApplicable))
    return {"contractId": contract_id, "invoiceDate": payload.date, "rentalDays": use["days"], "kmDriven": use["driven"],
            "excessKm": use["excess"], "totalAmount": totals.totalAmount, "taxAmount": totals.taxAmount,
            "grandTotal": totals.grandTotal,
            "lines": [{"itemTypeId": l.itemTypeId, "description": l.description, "quantity": l.qty, "rate": l.rate,
                       "taxAmount": c["taxAmount"], "amount": c["amount"]} for l, c in zip(payload.lines, totals.lines)]}


@router.post("/contracts/{contract_id}/closing-invoice", status_code=status.HTTP_201_CREATED,
             summary="Create the closing invoice (draft sales invoice)")
def closing_invoice(contract_id: int, body: ClosingInvoiceIn, db: DbSession, user: CurrentUserDep):
    contract = rb.get_contract(db, contract_id)
    if contract.get("ExcessKmCharged") and contract.get("OtherChargesCharged"):
        raise Conflict("The closing invoice has already been raised")
    payload, use = _closing_payload(db, contract, body)
    db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(
        RentalInvoiced=True, ExcessKmCharged=True, OtherChargesCharged=True))
    loaded = sales_invoice.create(db, payload, user, financial_year_for_date(db, payload.date))
    return serialize(db, sales_invoice, loaded)


# ------------------------------------------------------------------ vehicle replacement
class ReplacementIn(APIModel):
    newVehicleId: int = Field(gt=0)
    dateTime: datetime
    returnedKm: int = Field(ge=0, description="Km reading of the vehicle coming back")
    returnedFuelLevelId: int | None = None
    newKmOut: int = Field(ge=0, description="Km reading of the vehicle going out")
    newFuelLevelId: int | None = None
    locationId: int | None = None
    reason: str | None = Field(None, max_length=500)
    staffId: int | None = None


@router.post("/contracts/{contract_id}/replace-vehicle", status_code=status.HTTP_201_CREATED,
             summary="Swap the vehicle on an open contract")
def replace_vehicle(contract_id: int, body: ReplacementIn, db: DbSession, user: CurrentUserDep):
    contract = rb.get_contract(db, contract_id)
    if contract["Status"] != _ids().contract_status_open:
        raise BusinessRuleError("The contract is not open")
    current = _active_assignment(db, contract_id)
    if current is None:
        raise BusinessRuleError("The contract has no vehicle out")
    if current["VehicleId"] == body.newVehicleId:
        raise BusinessRuleError("The new vehicle is the one already on the contract")
    if db.execute(select(VEHICLE.c.VehicleId).where(VEHICLE.c.VehicleId == body.newVehicleId)).first() is None:
        raise NotFound("New vehicle not found")
    busy = db.execute(select(ASSIGNMENT.c.ContractId).where(ASSIGNMENT.c.VehicleId == body.newVehicleId,
                                                            ASSIGNMENT.c.DatetimeIn.is_(None))).first()
    if busy:
        raise Conflict(f"The new vehicle is out on contract {busy.ContractId}")
    if current["KmOut"] is not None and body.returnedKm < current["KmOut"]:
        raise BusinessRuleError("The returned km reading is below the checkout reading")
    now, loc = datetime.now(), body.locationId or contract["ContractLocId"]
    ids = _ids()
    db.execute(update(ASSIGNMENT).where(ASSIGNMENT.c.Id == current["Id"]).values(
        DatetimeIn=body.dateTime, DTIN=body.dateTime, KmIn=body.returnedKm, FuelLevelIdIn=body.returnedFuelLevelId,
        LocationIn=loc, ContractVehicleStatus=ids.contract_vehicle_status_closed))
    new_id = db.execute(insert(ASSIGNMENT).values(
        ContractId=contract_id, VehicleId=body.newVehicleId, ContractVehicleStatus=ids.contract_vehicle_status_active,
        DatetimeOut=body.dateTime, KmOut=body.newKmOut, FuelLevelIdOut=body.newFuelLevelId, LocationOut=loc)
    ).inserted_primary_key[0]
    db.execute(insert(REPLACEMENT).values(
        ContractId=contract_id, TakingVehicleId=current["VehicleId"], TakingDateTime=body.dateTime,
        TakingKm=body.returnedKm, TakingLocation=loc, TakingFuel=body.returnedFuelLevelId,
        GivingVehicleId=body.newVehicleId, GivingDateTime=body.dateTime, GivingKm=body.newKmOut, GivingLocation=loc,
        GivingFuel=body.newFuelLevelId, ReplacementReason=body.reason, StaffId=body.staffId, CreatedDate=now,
        CreatedBy=user.userId, UpdatedDate=now, UpdatedBy=user.userId, LocId=loc))
    db.execute(update(VEHICLE).where(VEHICLE.c.VehicleId == current["VehicleId"]).values(LatestKmRdg=body.returnedKm))
    db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(
        VehicleId=body.newVehicleId, UpdatedBy=user.userId, UpdatedDate=now))
    db.commit()
    return {"contractId": contract_id, "previousAssignmentId": current["Id"], "newAssignmentId": new_id,
            "vehicleId": body.newVehicleId}


# ------------------------------------------------------------------ fines and tolls: shared
def contract_for(db, vehicle_id: int | None, when: datetime | None) -> dict | None:
    """The contract whose vehicle assignment covered ``when``."""
    if not vehicle_id or when is None:
        return None
    row = db.execute(
        select(ASSIGNMENT.c.ContractId).where(
            ASSIGNMENT.c.VehicleId == vehicle_id, ASSIGNMENT.c.DatetimeOut <= when,
            or_(ASSIGNMENT.c.DatetimeIn.is_(None), ASSIGNMENT.c.DatetimeIn >= when))
        .order_by(ASSIGNMENT.c.DatetimeOut.desc()).limit(1)).first()
    if row is None:
        return None
    c = db.execute(select(CONTRACT.c.ContractId, CONTRACT.c.ContractRefNo, CONTRACT.c.CustomerId, CONTRACT.c.CustomerName)
                   .where(CONTRACT.c.ContractId == row.ContractId)).mappings().first()
    return dict(c) if c else None


class ChargeInvoiceIn(APIModel):
    ids: list[str] = Field(min_length=1, description="Ticket numbers (fines) or TRANSIDs (Salik)")
    salesAccountId: int = Field(gt=0, description="Ledger credited with the surcharge")
    exchangeRateId: int = Field(1, gt=0)
    invoiceDate: datetime | None = None
    surchargePerItem: Decimal = Field(Decimal("0"), ge=0, description="Admin fee added per fine / toll")
    creditPeriod: int = Field(0, ge=0)


def _invoice_charges(db, user, body: ChargeInvoiceIn, items: list[dict], *, voucher_type_id: int, item_name: str,
                     surcharge_name: str, label: str):
    """One draft invoice per contract; returns (invoice, items) pairs."""
    by_contract: dict[int, list[dict]] = {}
    for it in items:
        if it["contract"] is None:
            raise BusinessRuleError(f"{label} {it['key']} is not on any contract; it cannot be invoiced")
        by_contract.setdefault(it["contract"]["ContractId"], []).append(it)
    when = rb._day(body.invoiceDate or datetime.now())
    results = []
    for contract_id, group in by_contract.items():
        contract = rb.get_contract(db, contract_id)
        charge, fee = rb._item_type(db, item_name), rb._item_type(db, surcharge_name) if body.surchargePerItem > 0 else None
        lines = []
        for it in group:
            lines.append(SalesLineIn(itemTypeId=charge.ItemType, vehicleId=it["vehicleId"] or None, qty=1, rate=it["amount"],
                                     unitId=1, taxId=_ids().tax_none, description=it["description"]))
            if fee is not None:
                lines.append(SalesLineIn(itemTypeId=fee.ItemType, vehicleId=it["vehicleId"] or None, qty=1,
                                         rate=body.surchargePerItem, unitId=1, taxId=fee.TaxId or _ids().tax_none,
                                         description=f"Admin fee {it['key']}"))
        payload = SalesInvoiceIn(
            voucherTypeId=voucher_type_id, date=when, ledgerId=contract["CustomerId"], salesAccount=body.salesAccountId,
            creditPeriod=body.creditPeriod, exchangeRateId=body.exchangeRateId, contractId=contract_id,
            contractRefNo=contract["ContractRefNo"], vehicleNos=", ".join(sorted({i["plate"] or "" for i in group})),
            trafficFineNo=", ".join(i["key"] for i in group)[:250] if voucher_type_id == _ids().voucher_fine_invoice else None,
            narration=f"{label}s for contract {contract['ContractRefNo']}", post=False, lines=lines)
        results.append((payload, contract_id, group))
    return results, when


# ------------------------------------------------------------------ traffic fines
class FineIn(APIModel):
    TICKETNO: str = Field(min_length=1, max_length=100)
    VEHICLEID: int = Field(gt=0)
    FINEDATETIME: datetime
    AMOUNT: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    AUTHORITY: str | None = Field(None, max_length=100)
    TRAFFICFILEID: str | None = Field(None, max_length=100)
    PLATEDETAILS: str | None = Field(None, max_length=100)
    BLACKPOINTS: int | None = Field(None, ge=0)
    FINEDESCRIPTION: str | None = None
    ACKNOWLEDGMENT: Decimal | None = None
    PAID: bool = False


def _fine_out(db, row: dict) -> dict:
    contract = contract_for(db, row["VEHICLEID"], row["FINEDATETIME"])
    plate = db.scalar(select(VEHICLE.c.PlateNo).where(VEHICLE.c.VehicleId == row["VEHICLEID"]))
    return {**row, "plateNo": plate, "invoiced": bool(row["VOUCHERNO"]), "contractId": contract["ContractId"] if contract else None,
            "contractRefNo": contract["ContractRefNo"] if contract else None,
            "customerName": contract["CustomerName"] if contract else None}


def _get_fine(db, ticket: str) -> dict:
    row = db.execute(select(FINE).where(FINE.c.TICKETNO == ticket)).mappings().first()
    if row is None:
        raise NotFound(f"Traffic fine {ticket} not found")
    return dict(row)


@fines_router.get("", summary="Traffic fines with the contract each one falls on")
def list_fines(db: DbSession, q: str | None = None, vehicleId: int | None = None, invoiced: bool | None = None,
               fromDate: datetime | None = None, toDate: datetime | None = None,
               offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    stmt = select(FINE)
    if q:
        stmt = stmt.where(or_(FINE.c.TICKETNO.ilike(f"%{q}%"), FINE.c.PLATEDETAILS.ilike(f"%{q}%")))
    if vehicleId:
        stmt = stmt.where(FINE.c.VEHICLEID == vehicleId)
    if invoiced is not None:
        empty = or_(FINE.c.VOUCHERNO.is_(None), FINE.c.VOUCHERNO == "")
        stmt = stmt.where(~empty if invoiced else empty)
    if fromDate:
        stmt = stmt.where(FINE.c.FINEDATETIME >= fromDate)
    if toDate:
        stmt = stmt.where(FINE.c.FINEDATETIME <= toDate)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(FINE.c.FINEDATETIME.desc()).offset(offset).limit(limit)).mappings()
    return {"items": [_fine_out(db, dict(r)) for r in rows], "total": total, "offset": offset, "limit": limit}


@fines_router.get("/{ticket_no}")
def get_fine(ticket_no: str, db: DbSession):
    return _fine_out(db, _get_fine(db, ticket_no))


@fines_router.post("", status_code=status.HTTP_201_CREATED, summary="Record a traffic fine")
def add_fine(body: FineIn, db: DbSession):
    if db.execute(select(FINE.c.TICKETNO).where(FINE.c.TICKETNO == body.TICKETNO)).first():
        raise Conflict(f"Ticket {body.TICKETNO} already exists")
    if db.execute(select(VEHICLE.c.VehicleId).where(VEHICLE.c.VehicleId == body.VEHICLEID)).first() is None:
        raise NotFound("Vehicle not found")
    db.execute(insert(FINE).values(**body.model_dump(), DOWNLOADDATE=datetime.now(), VOUCHERNO="", ISPOSTED=False))
    db.commit()
    return get_fine(body.TICKETNO, db)


@fines_router.put("/{ticket_no}", summary="Edit a fine that is not invoiced")
def edit_fine(ticket_no: str, body: FineIn, db: DbSession):
    fine = _get_fine(db, ticket_no)
    if fine["VOUCHERNO"]:
        raise Conflict("The fine is already invoiced")
    if body.TICKETNO != ticket_no:
        raise BusinessRuleError("The ticket number cannot be changed")
    db.execute(update(FINE).where(FINE.c.TICKETNO == ticket_no).values(**body.model_dump()))
    db.commit()
    return get_fine(ticket_no, db)


@fines_router.delete("/{ticket_no}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fine(ticket_no: str, db: DbSession):
    if _get_fine(db, ticket_no)["VOUCHERNO"]:
        raise Conflict("The fine is already invoiced")
    db.execute(FINE.delete().where(FINE.c.TICKETNO == ticket_no))
    db.commit()


@fines_router.post("/invoice", status_code=status.HTTP_201_CREATED,
                   summary="Invoice fines to the customers of the contracts they fall on (one invoice per contract)")
def invoice_fines(body: ChargeInvoiceIn, db: DbSession, user: CurrentUserDep):
    items = []
    for ticket in dict.fromkeys(body.ids):
        fine = _fine_out(db, _get_fine(db, ticket))
        if fine["invoiced"]:
            raise Conflict(f"Fine {ticket} is already invoiced ({fine['VOUCHERNO']})")
        items.append({"key": ticket, "amount": _money(fine["AMOUNT"]), "vehicleId": fine["VEHICLEID"], "plate": fine["plateNo"],
                      "contract": {"ContractId": fine["contractId"], "ContractRefNo": fine["contractRefNo"]} if fine["contractId"] else None,
                      "description": f"Traffic fine {ticket} {fine['FINEDATETIME']:%d/%m/%Y %H:%M} {fine['AUTHORITY'] or ''}".strip()})
    groups, when = _invoice_charges(db, user, body, items, voucher_type_id=_ids().voucher_fine_invoice,
                                    item_name="Traffic Fine", surcharge_name="Traffic Fine Surcharge", label="Fine")
    fy, invoices = financial_year_for_date(db, when), []
    for payload, contract_id, group in groups:
        db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(FineInvoiced=True))
        loaded = sales_invoice.create(db, payload, user, fy)
        db.execute(update(FINE).where(FINE.c.TICKETNO.in_([g["key"] for g in group])).values(
            VOUCHERNO=loaded.master.invoiceNo, ISPOSTED=True, INVOICE_REMARKS=f"SI {loaded.master.salesMasterId}"[:50]))
        db.commit()
        invoices.append(serialize(db, sales_invoice, loaded))
    return invoices


# ------------------------------------------------------------------ Salik tolls
def _toll_out(db, row: dict) -> dict:
    vehicle = db.execute(select(VEHICLE.c.VehicleId).where(VEHICLE.c.PlateNo == row["PLATENO"])).first() if row["PLATENO"] else None
    vehicle_id = vehicle.VehicleId if vehicle else None
    contract = contract_for(db, vehicle_id, row["DATEANDTIME"])
    return {**row, "vehicleId": vehicle_id, "invoiced": bool(row["INVOICENO"]),
            "contractId": contract["ContractId"] if contract else None,
            "contractRefNo": contract["ContractRefNo"] if contract else None,
            "customerName": contract["CustomerName"] if contract else None}


@salik_router.get("", summary="Salik tolls with the contract each one falls on")
def list_tolls(db: DbSession, plateNo: str | None = None, invoiced: bool | None = None,
               fromDate: datetime | None = None, toDate: datetime | None = None,
               offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500)):
    stmt = select(TOLL)
    if plateNo:
        stmt = stmt.where(TOLL.c.PLATENO.ilike(f"%{plateNo}%"))
    if invoiced is not None:
        empty = or_(TOLL.c.INVOICENO.is_(None), TOLL.c.INVOICENO == "")
        stmt = stmt.where(~empty if invoiced else empty)
    if fromDate:
        stmt = stmt.where(TOLL.c.DATEANDTIME >= fromDate)
    if toDate:
        stmt = stmt.where(TOLL.c.DATEANDTIME <= toDate)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(TOLL.c.DATEANDTIME.desc()).offset(offset).limit(limit)).mappings()
    return {"items": [_toll_out(db, dict(r)) for r in rows], "total": total, "offset": offset, "limit": limit}


@salik_router.post("/invoice", status_code=status.HTTP_201_CREATED,
                   summary="Invoice Salik tolls to the customers of the contracts they fall on")
def invoice_tolls(body: ChargeInvoiceIn, db: DbSession, user: CurrentUserDep):
    items = []
    for key in dict.fromkeys(body.ids):
        row = db.execute(select(TOLL).where(TOLL.c.TRANSID == int(key))).mappings().first() if key.isdigit() else None
        if row is None:
            raise NotFound(f"Salik toll {key} not found")
        toll = _toll_out(db, dict(row))
        if toll["invoiced"]:
            raise Conflict(f"Toll {key} is already invoiced ({toll['INVOICENO']})")
        items.append({"key": key, "amount": _money(toll["AMOUNT"]), "vehicleId": toll["vehicleId"], "plate": toll["PLATENO"],
                      "contract": {"ContractId": toll["contractId"], "ContractRefNo": toll["contractRefNo"]} if toll["contractId"] else None,
                      "description": f"Salik {toll['DATEANDTIME']:%d/%m/%Y %H:%M} {toll['LOCATION'] or ''}".strip()})
    groups, when = _invoice_charges(db, user, body, items, voucher_type_id=_ids().voucher_salik_invoice,
                                    item_name="Salik", surcharge_name="Salik Surcharge", label="Salik toll")
    fy, invoices = financial_year_for_date(db, when), []
    for payload, contract_id, group in groups:
        db.execute(update(CONTRACT).where(CONTRACT.c.ContractId == contract_id).values(SalikInvoiced=True))
        loaded = sales_invoice.create(db, payload, user, fy)
        db.execute(update(TOLL).where(TOLL.c.TRANSID.in_([int(g["key"]) for g in group])).values(
            INVOICENO=loaded.master.invoiceNo, INVOICEGENDATE=datetime.now(), ISPOSTED=True))
        db.commit()
        invoices.append(serialize(db, sales_invoice, loaded))
    return invoices


