"""Dropdown data for the vehicle and contract screens (ported from the FleetTrack backend).

Each endpoint returns the rows of one reference table with their original column names, which is
what the pages read (e.g. MakeId/MakeName). Dependent lists take the parent id as a query parameter.
"""
from dataclasses import dataclass

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.core.config import get_legacy_ids
from app.db import models as m
from app.modules.accounts.service import group_descendants
from app.shared.deps import DbSession

router = APIRouter(prefix="/lookups", tags=["Fleet: Lookups"])


def _table(obj):
    return getattr(obj, "__table__", obj)


@dataclass(frozen=True)
class Spec:
    source: object
    order: str | None = None
    parent: tuple[str, str] | None = None        # (query parameter, column)
    columns: tuple[str, ...] | None = None       # None = every column
    where: tuple[tuple[str, object], ...] = ()   # fixed column filters
    distinct: bool = False


SPECS: dict[str, Spec] = {
    "states": Spec(m.VtVehStateMaster, "StateId"),
    "plate-categories": Spec(m.VtVehPlateCategoryMaster, "PlateCategoryId", parent=("state_id", "StateId")),
    "plate-codes": Spec(m.VtVehPlateCodeMaster, "PlateCodeId", parent=("plate_category_id", "PlateCategoryId")),
    "makes": Spec(m.VtVehMakeMaster, "MakeName"),
    "models": Spec(m.VtVehModelMaster, "ModelName", parent=("make_id", "MakeId")),
    "engine-capacities": Spec(m.VtVehEngineCapacityMaster, "EngineCapacityId", parent=("model_id", "ModelId")),
    "vehicle-types": Spec(m.VtVehTypeMaster, "TypeId"),
    "fuel-types": Spec(m.VtVehFuelTypeMaster, "FuelTypeId"),
    "fuel-capacity-units": Spec(m.VtVehFuelCapacityUnitMaster, "FuelCapUnitId"),
    "transmission-types": Spec(m.VtVehTransmissionMaster, "TransmissionId"),
    "colours": Spec(m.VtVehColourMaster, "ColourName"),
    "insurance-policies": Spec(m.VtVehInsurancePolicyMaster, "InsurancePolicyId"),
    "insurance-companies": Spec(m.VtVehInsuranceCompanyMaster, "InsuranceCompanyName", distinct=True),
    "insurance-types": Spec(m.VtVehInsuranceTypeMaster, "InsuranceTypeId"),
    "tc-nos": Spec(m.VtVehTCNoMaster, "TCNoId", distinct=True),
    "tariff-groups": Spec(m.VtVehTariffGroupMaster, "TariffGroupName"),
    "company-branches": Spec(m.VtCompanyBranchMaster, "BranchId"),
    "locations": Spec(m.VtVehLocationMaster, "LocationName"),
    "statuses": Spec(m.VtStatusMaster, "StatusId"),
    "contract-statuses": Spec(m.VtStatusMaster, "StatusId", where=(("StatusTypeId", 2),)),
    "contract-types": Spec(m.VehicleContractType, "contractType"),
    "payment-modes": Spec(m.PaymentMode, "paymentMode"),
    "discount-types": Spec(m.t_VT_DiscountType, "DiscountTypeId"),
    "billing-types": Spec(m.t_tbl_SalesInvoiceBillingType, "invoiceTypeId"),
    "visa-types": Spec(m.VtVisaType, "Id"),
    "license-types": Spec(m.VtDLTypes, "DLTypeId"),
    "nationalities": Spec(m.t_VT_Nationality, "NationalityName"),
    "fuel-levels": Spec(m.VtVehFuelLevelMaster, "FuelLevelId"),
    "customer-types": Spec(m.VtLookupTable, "LookupId", where=(("LookupType", "CustomerType"),)),
    "sales-persons": Spec(m.Employee, "employeeId",
                          columns=("employeeId", "employeeName", "employeeCode", "isActive")),
    # Staff who check vehicles out; never return the Password column.
    "application-users": Spec(m.t_VT_ApplicationUsers, "UserID",
                              columns=("UserID", "UserName", "DisplayName", "UserCode", "SalesPersonId")),
}
SPECS["users"] = SPECS["application-users"]


def _rows(db, spec: Spec, parent_value=None) -> list[dict]:
    table = _table(spec.source)
    cols = [table.c[c] for c in spec.columns] if spec.columns else list(table.c)
    stmt = select(*cols)
    if spec.parent is not None:
        stmt = stmt.where(table.c[spec.parent[1]] == parent_value)
    for column, value in spec.where:
        stmt = stmt.where(table.c[column] == value)
    if spec.distinct:
        stmt = stmt.distinct()
    if spec.order:
        stmt = stmt.order_by(table.c[spec.order])
    return [dict(r) for r in db.execute(stmt).mappings()]


def _register(path: str, spec: Spec) -> None:
    if spec.parent is None:
        def endpoint(db: DbSession):
            return _rows(db, spec)
    else:
        param = spec.parent[0]

        def endpoint(db: DbSession, parent: int = Query(..., alias=param)):  # type: ignore[no-redef]
            return _rows(db, spec, parent)
    endpoint.__name__ = f"lookup_{path.replace('-', '_')}"
    router.add_api_route(f"/{path}", endpoint, methods=["GET"], summary=f"Lookup: {path}")


for _path, _spec in SPECS.items():
    _register(_path, _spec)


@router.get("/customers", summary="Lookup: customers (Sundry Debtors)")
def customers(db: DbSession, q: str | None = None):
    led = m.AccountLedger
    stmt = select(led.ledgerId, led.ledgerName, led.mobile, led.phone, led.email, led.address, led.CustomerIdNo,
                  led.CustomerIdExpiry, led.isCorporate).where(
        led.accountGroupId.in_(group_descendants(db, get_legacy_ids().group_sundry_debtors)))
    if q:
        stmt = stmt.where(led.ledgerName.ilike(f"%{q}%"))
    return [dict(r) for r in db.execute(stmt.order_by(led.ledgerName)).mappings()]


@router.get("/customer-users", summary="Lookup: drivers used on a customer's earlier contracts")
def customer_users(db: DbSession, customer_id: int, q: str | None = None):
    drv, con = m.VtContractDriverDtls.__table__, m.VtContractMaster.__table__
    cols = [drv.c[c] for c in ("ContractDriverId", "ContractId", "UserName", "Phone", "Mobile", "Email", "DateOfBirth",
                               "NationalityId", "PassportNo", "PassportExpiryDate", "VisaType", "VisaExpiryDate",
                               "DrivingLicenseType", "DrivingLicenseNo", "DLPlaceOfIssue", "DLIssueDate", "DLExpiryDate")]
    stmt = select(*cols).select_from(drv.join(con, drv.c.ContractId == con.c.ContractId)).where(
        con.c.CustomerId == customer_id)
    if q:
        stmt = stmt.where(drv.c.UserName.ilike(f"%{q}%"))
    return [dict(r) for r in db.execute(stmt.distinct().order_by(drv.c.UserName)).mappings()]
