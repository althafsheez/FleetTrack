"""Small read-only endpoints the voucher screens need: next voucher number, vehicles, a customer's
contracts, and the status of post-dated cheques."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.accounting.documents import DocumentService
from app.accounting.numbering import next_voucher_number, suffix_prefix_for
from app.accounting.voucher_types import get_voucher_type, is_automatic
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError
from app.db import models as m
from app.shared.deps import DbSession
from app.shared.schemas import APIModel

router = APIRouter(tags=["Lookups"])


def _services() -> dict[str, DocumentService]:
    from app.modules.inventory import service as inv
    from app.modules.purchase import services as pur
    from app.modules.sales import services as sal
    from app.modules.vouchers import services as vou
    found = {}
    for module in (vou, sal, pur, inv):
        for value in vars(module).values():
            if isinstance(value, DocumentService):
                found[value.type_of_voucher.lower()] = value
    return found


class NumberingPreview(APIModel):
    voucherTypeId: int
    voucherTypeName: str | None = None
    typeOfVoucher: str | None = None
    numberingMethod: str
    automatic: bool
    suffixPrefixId: int = 0
    prefix: str | None = None
    suffix: str | None = None
    startIndex: int | None = None
    widthOfNumericalPart: int | None = None
    prefillWithZero: bool | None = None
    nextVoucherNo: str | None = None
    nextInvoiceNo: str | None = None
    fromDate: datetime | None = None
    toDate: datetime | None = None


@router.get("/lookups/next-voucher-number", response_model=NumberingPreview,
            summary="The number the next voucher of this type would get (nothing is reserved)")
def numbering_preview(voucherTypeId: int, db: DbSession, date: datetime | None = None):
    on = date or datetime.now()
    vt = get_voucher_type(db, voucherTypeId)
    service = _services().get((vt.typeOfVoucher or "").lower())
    if service is None:
        raise BusinessRuleError(f"Numbering preview is not available for '{vt.typeOfVoucher}'")
    sp = suffix_prefix_for(db, voucherTypeId, on)
    out = {"voucherTypeId": voucherTypeId, "voucherTypeName": vt.voucherTypeName, "typeOfVoucher": vt.typeOfVoucher,
           "numberingMethod": vt.methodOfVoucherNumbering or "Automatic", "automatic": is_automatic(vt)}
    if sp is not None:
        out.update(suffixPrefixId=sp.suffixprefixId, prefix=sp.prefix, suffix=sp.suffix,
                   startIndex=int(sp.startIndex or 0) or None, widthOfNumericalPart=sp.widthOfNumericalPart,
                   prefillWithZero=sp.prefillWithZero, fromDate=sp.fromDate, toDate=sp.toDate)
    if out["automatic"]:
        number = next_voucher_number(db, service.master, voucherTypeId, on, lock=False)
        out.update(nextVoucherNo=number.voucherNo, nextInvoiceNo=number.invoiceNo)
    return out


class VehicleOption(APIModel):
    id: int
    plateNo: str


@router.get("/lookups/vehicles", response_model=list[VehicleOption])
def vehicles(db: DbSession, search: str | None = None, limit: int = Query(200, ge=1, le=1000)):
    v = m.VtVehVehicleMaster
    stmt = select(v.VehicleId, v.PlateNo).order_by(v.PlateNo).limit(limit)
    if search:
        stmt = stmt.where(v.PlateNo.ilike(f"%{search}%"))
    return [{"id": vid, "plateNo": plate} for vid, plate in db.execute(stmt)]


class ContractOption(APIModel):
    id: int
    contractRefNo: str


@router.get("/lookups/contracts", response_model=list[ContractOption], summary="Rental contracts of a customer")
def contracts(db: DbSession, customerId: int, limit: int = Query(200, ge=1, le=1000)):
    c = m.VtContractMaster
    rows = db.execute(select(c.ContractId, c.ContractRefNo).where(c.CustomerId == customerId)
                      .order_by(c.ContractId.desc()).limit(limit))
    return [{"id": cid, "contractRefNo": ref} for cid, ref in rows]


class PdcInstrument(APIModel):
    pdcType: Literal["PDC Payable", "PDC Receivable"]
    pdcMasterId: int
    voucherTypeId: int | None
    voucherTypeName: str | None = None
    voucherNo: str | None
    invoiceNo: str | None
    date: datetime | None
    ledgerId: int | None
    ledgerName: str | None = None
    bankId: int | None
    bankName: str | None = None
    controlLedgerId: int
    controlLedgerName: str | None = None
    amount: Decimal | None
    chequeNo: str | None
    chequeDate: datetime | None
    narration: str | None = None
    status: Literal["Pending", "Cleared", "Bounced"]
    clearanceId: int | None = None
    clearanceDate: datetime | None = None


@router.get("/pdc-instruments", response_model=list[PdcInstrument],
            summary="Post-dated cheques with their clearance status")
def pdc_instruments(db: DbSession, pdcType: Literal["PDC Payable", "PDC Receivable"],
                    status: Literal["Pending", "Cleared", "Bounced"] | None = None,
                    ids: str | None = Query(None, description="Comma-separated PDC master ids"),
                    limit: int = Query(200, ge=1, le=1000)):
    ids_ = get_legacy_ids()
    payable = pdcType == "PDC Payable"
    model = m.PDCPayableMaster if payable else m.PDCReceivableMaster
    pk = model.__mapper__.primary_key[0]
    control = ids_.ledger_pdc_payable if payable else ids_.ledger_pdc_receivable
    clr = m.PDCClearanceMaster
    party, bank = m.AccountLedger.__table__.alias("party"), m.AccountLedger.__table__.alias("bank")
    stmt = (
        select(model, m.VoucherType.voucherTypeName, party.c.ledgerName.label("ledgerName"),
               bank.c.ledgerName.label("bankName"), clr.PDCClearanceMasterId, clr.status.label("clrStatus"),
               clr.date.label("clrDate"))
        .join(m.VoucherType, m.VoucherType.voucherTypeId == model.voucherTypeId, isouter=True)
        .join(party, party.c.ledgerId == model.ledgerId, isouter=True)
        .join(bank, bank.c.ledgerId == model.bankId, isouter=True)
        .join(clr, (clr.againstId == pk) & (clr.type == pdcType), isouter=True)
        .order_by(model.chequeDate, pk)
    )
    if ids:
        wanted = [int(x) for x in ids.split(",") if x.strip().isdigit()]
        stmt = stmt.where(pk.in_(wanted or [-1]))
    if status == "Pending":
        stmt = stmt.where(clr.PDCClearanceMasterId.is_(None))
    elif status:
        stmt = stmt.where(clr.status == status)
    control_name = db.scalar(select(m.AccountLedger.ledgerName).where(m.AccountLedger.ledgerId == control))
    out = []
    for row in db.execute(stmt.limit(limit)):
        pdc = row[0]
        out.append({
            "pdcType": pdcType, "pdcMasterId": getattr(pdc, pk.key), "voucherTypeId": pdc.voucherTypeId,
            "voucherTypeName": row.voucherTypeName, "voucherNo": pdc.voucherNo, "invoiceNo": pdc.invoiceNo,
            "date": pdc.date, "ledgerId": pdc.ledgerId, "ledgerName": row.ledgerName, "bankId": pdc.bankId,
            "bankName": row.bankName, "controlLedgerId": control, "controlLedgerName": control_name,
            "amount": pdc.amount, "chequeNo": pdc.chequeNo, "chequeDate": pdc.chequeDate, "narration": pdc.narration,
            "status": row.clrStatus or "Pending", "clearanceId": row.PDCClearanceMasterId, "clearanceDate": row.clrDate,
        })
    return out




class LedgerOption(APIModel):
    id: int
    name: str | None


@router.get("/lookups/pdc-control-ledger", response_model=LedgerOption,
            summary="The PDC Payable / PDC Receivable control ledger the postings use")
def pdc_control_ledger(db: DbSession, pdcType: Literal["PDC Payable", "PDC Receivable"]):
    ids = get_legacy_ids()
    ledger_id = ids.ledger_pdc_payable if pdcType == "PDC Payable" else ids.ledger_pdc_receivable
    ledger = db.get(m.AccountLedger, ledger_id)
    return {"id": ledger_id, "name": ledger.ledgerName if ledger else None}
