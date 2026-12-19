"""Router factory for DocumentService subclasses: register, detail, create, edit, delete, post/unpost."""
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import create_model
from sqlalchemy import select

from app.accounting import party_balance
from app.accounting.documents import DocumentService, Loaded
from app.db.models import AccountLedger, ExchangeRate, PartyBalance, VoucherType, VtVehVehicleMaster
from app.shared.crud import AUDIT_COLUMNS
from app.shared.deps import CurrentUserDep, DbSession, FinancialYearDep, require_privilege
from app.shared.pagination import PageParams, page_params
from app.shared.schemas import APIModel, Page

_schema_cache: dict[type, type] = {}


def read_schema(model, name: str | None = None, extra: dict[str, Any] | None = None):
    if model in _schema_cache and not extra:
        return _schema_cache[model]
    fields = {}
    for col in model.__table__.columns:
        if col.key in AUDIT_COLUMNS:
            continue
        try:
            py = col.type.python_type
        except NotImplementedError:  # pragma: no cover
            py = str
        fields[col.key] = (Optional[py], None)
    fields.update(extra or {})
    schema = create_model(name or f"{model.__name__}Out", __base__=APIModel, **fields)
    if not extra:
        _schema_cache[model] = schema
    return schema


class BillAllocationOut(APIModel):
    ledgerId: int | None = None
    ledgerName: str | None = None
    referenceType: str | None = None
    voucherTypeId: int | None = None
    voucherNo: str | None = None
    invoiceNo: str | None = None
    againstVoucherTypeId: int | None = None
    againstVoucherNo: str | None = None
    debit: Any = None
    credit: Any = None
    posted: bool = True


def _detail_dict(db, x, ledgers: dict, rates: dict, plates: dict) -> dict:
    row = {c.key: getattr(x, c.key) for c in x.__mapper__.column_attrs}
    if "ledgerId" in row:
        led = ledgers.get(row["ledgerId"])
        row["ledgerName"] = led.ledgerName if led else None
        row["billByBill"] = bool(led.billByBill) if led else False
    if "exchangeRateId" in row:
        row["exchangeRate"] = rates.get(row["exchangeRateId"], 1)
    vehicle = row.get("Vehicle") if "Vehicle" in row else row.get("vehicleId")
    if vehicle is not None:
        row["vehicleId"] = vehicle or None
        row["vehicleNo"] = plates.get(vehicle)
    return row


def serialize(db, service: DocumentService, loaded: Loaded) -> dict:
    m = loaded.master
    out = {c.key: getattr(m, c.key) for c in m.__mapper__.column_attrs}
    details = loaded.details
    ledger_ids = {getattr(x, "ledgerId", None) for x in details} - {None}
    ledgers = {l.ledgerId: l for l in db.scalars(select(AccountLedger).where(AccountLedger.ledgerId.in_(ledger_ids)))} if ledger_ids else {}
    rate_ids = {getattr(x, "exchangeRateId", None) for x in details} - {None}
    rates = dict(db.execute(select(ExchangeRate.exchangeRateId, ExchangeRate.rate).where(
        ExchangeRate.exchangeRateId.in_(rate_ids))).all()) if rate_ids else {}
    vehicle_ids = {getattr(x, "Vehicle", None) or getattr(x, "vehicleId", None) for x in details} - {None, 0}
    plates = dict(db.execute(select(VtVehVehicleMaster.VehicleId, VtVehVehicleMaster.PlateNo).where(
        VtVehVehicleMaster.VehicleId.in_(vehicle_ids))).all()) if vehicle_ids else {}
    out["details"] = [_detail_dict(db, x, ledgers, rates, plates) for x in details]
    vt = db.get(VoucherType, m.voucherTypeId) if getattr(m, "voucherTypeId", None) else None
    out["voucherTypeName"] = vt.voucherTypeName if vt else None
    if service.has_accounting:
        ref = service.ref_of(m)
        rows = [
            {c.key: getattr(r, c.key) for c in r.__mapper__.column_attrs} | {"posted": True}
            for r in db.scalars(select(PartyBalance).where(
                party_balance._voucher_filter(PartyBalance, ref.voucherTypeId, ref.voucherNo)))
        ] + [r | {"posted": False} for r in party_balance.unposted_allocations(db, ref.voucherTypeId, ref.voucherNo)]
        names = dict(db.execute(select(AccountLedger.ledgerId, AccountLedger.ledgerName).where(
            AccountLedger.ledgerId.in_({r["ledgerId"] for r in rows}))).all()) if rows else {}
        out["billAllocations"] = [r | {"ledgerName": names.get(r["ledgerId"])} for r in rows]
    if hasattr(m, "ledgerId"):
        led = db.get(AccountLedger, m.ledgerId) if m.ledgerId else None
        out["ledgerName"] = led.ledgerName if led else None
    return out


def build_document_router(service: DocumentService, *, prefix: str, tag: str, form_name: str, body_model,
                          extra_routes=None) -> APIRouter:
    detail_schema = read_schema(service.detail, f"{service.detail.__name__}Line", {
        "ledgerName": (Optional[str], None), "billByBill": (Optional[bool], None),
        "exchangeRate": (Optional[Any], None), "vehicleId": (Optional[int], None),
        "vehicleNo": (Optional[str], None)}) if service.detail else None
    out_extra: dict[str, Any] = {"ledgerName": (Optional[str], None), "voucherTypeName": (Optional[str], None)}
    if detail_schema:
        out_extra["details"] = (list[detail_schema], [])
    if service.has_accounting:
        out_extra["billAllocations"] = (list[BillAllocationOut], [])
    Out = read_schema(service.master, f"{service.master.__name__}Document", out_extra)
    ListItem = read_schema(service.master, f"{service.master.__name__}ListItem",
                           {"voucherTypeName": (Optional[str], None), "ledgerName": (Optional[str], None),
                            "detailAccountNames": (list[str], []), "lineCount": (int, 0)})

    router = APIRouter(prefix=prefix, tags=[tag])
    view, save, remove = (require_privilege(form_name, a) for a in ("View", "Save", "Delete"))
    label = service.label.lower()

    @router.get("", response_model=Page[ListItem], dependencies=[view], summary=f"{service.label} register")
    def register(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
                 voucherTypeId: int | None = None, voucherNo: str | None = None, ledgerId: int | None = None,
                 posted: bool | None = None, allYears: bool = Query(False, description="Ignore the financial year"),
                 amount: Decimal | None = None,
                 lineLedgerId: int | None = Query(None, description="Vouchers with this ledger on a line"),
                 chequeNo: str | None = None,
                 type: str | None = Query(None, description="Contra: Deposit or Withdraw"),
                 page: PageParams = Depends(page_params)):
        if toDate is not None and toDate.time() == datetime.min.time():
            toDate = toDate + timedelta(days=1) - timedelta(microseconds=1)
        return service.list(db, page, from_date=fromDate, to_date=toDate, voucher_type_id=voucherTypeId,
                            voucher_no=voucherNo, ledger_id=ledgerId, posted=posted,
                            financial_year_id=None if allYears else fy.financialYearId, amount=amount,
                            detail_ledger_id=lineLedgerId, cheque_no=chequeNo, master_type=type)

    if extra_routes:
        extra_routes(router)

    @router.get("/{master_id}", response_model=Out, dependencies=[view], summary=f"Get a {label}")
    def get(master_id: int, db: DbSession):
        return serialize(db, service, service.get(db, master_id))

    @router.post("", response_model=Out, status_code=status.HTTP_201_CREATED, dependencies=[save],
                 summary=f"Create a {label}")
    def create(body: body_model, db: DbSession, user: CurrentUserDep, fy: FinancialYearDep):
        return serialize(db, service, service.create(db, body, user, fy))

    @router.put("/{master_id}", response_model=Out, dependencies=[save], summary=f"Edit a {label}")
    def update(master_id: int, body: body_model, db: DbSession, user: CurrentUserDep, fy: FinancialYearDep):
        return serialize(db, service, service.update(db, master_id, body, user, fy))

    @router.delete("/{master_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[remove],
                   summary=f"Delete a {label} and reverse its postings")
    def delete(master_id: int, db: DbSession, user: CurrentUserDep):
        service.delete(db, master_id, user)

    if service.supports_draft:
        post_dep = require_privilege(form_name, "Post")

        @router.post("/{master_id}/post", response_model=Out, dependencies=[post_dep],
                     summary=f"Post a draft {label} to the ledgers")
        def post(master_id: int, db: DbSession, user: CurrentUserDep):
            return serialize(db, service, service.post(db, master_id, user))

        @router.post("/{master_id}/unpost", response_model=Out, dependencies=[post_dep],
                     summary=f"Reverse a posted {label}'s postings and return it to draft")
        def unpost(master_id: int, db: DbSession, user: CurrentUserDep):
            return serialize(db, service, service.unpost(db, master_id, user))

    return router
