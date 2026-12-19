"""Vehicle master (VT_Veh_VehicleMaster), ported from the FleetTrack backend."""
from datetime import datetime
from fastapi import APIRouter, Depends, Query, status
from pydantic import ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.shared.deps import CurrentUserDep, DbSession, require_privilege
from app.shared.pagination import PageParams, page_params
from app.shared.schemas import APIModel

router = APIRouter(prefix="/vehicles", tags=["Fleet: Vehicles"])
TABLE = m.VtVehVehicleMaster.__table__
VIEW, SAVE, DELETE = (require_privilege("frmVehicleMaster", a) for a in ("View", "Save", "Delete"))

# Field -> (lookup table, key column): every id a vehicle stores must exist.
REFERENCES = {
    "ModelId": (m.VtVehModelMaster, "ModelId"),
    "EngineCapacityId": (m.VtVehEngineCapacityMaster, "EngineCapacityId"),
    "PlateCodeId": (m.VtVehPlateCodeMaster, "PlateCodeId"),
    "InsurancePolicyId": (m.VtVehInsurancePolicyMaster, "InsurancePolicyId"),
    "InsuranceCompanyId": (m.VtVehInsuranceCompanyMaster, "InsuranceCompanyId"),
    "InsuranceTypeId": (m.VtVehInsuranceTypeMaster, "InsuranceTypeId"),
    "TCNoId": (m.VtVehTCNoMaster, "TCNoId"),
    "TypeId": (m.VtVehTypeMaster, "TypeId"),
    "FuelCapacityUnitId": (m.VtVehFuelCapacityUnitMaster, "FuelCapUnitId"),
    "TransmissionId": (m.VtVehTransmissionMaster, "TransmissionId"),
    "FuelTypeId": (m.VtVehFuelTypeMaster, "FuelTypeId"),
    "ColourId": (m.VtVehColourMaster, "ColourId"),
    "TariffGroupId": (m.VtVehTariffGroupMaster, "TariffGroupId"),
    "StatusId": (m.VtStatusMaster, "StatusId"),
    "BranchId": (m.VtCompanyBranchMaster, "BranchId"),
    "LocId": (m.VtVehLocationMaster, "LocationId"),
}
# Records that keep a vehicle from being deleted.
USED_BY = [
    (m.VtContractMaster.__table__.c.VehicleId, "contracts"),
    (m.VtContractVehicleMaster.__table__.c.VehicleId, "contract assignments"),
    (m.VtVehVehicleReplacement.__table__.c.TakingVehicleId, "vehicle replacements"),
    (m.VtVehVehicleReplacement.__table__.c.GivingVehicleId, "vehicle replacements"),
    (m.VtVehVehicleMovements.__table__.c.VehicleId, "vehicle movements"),
    (m.SalesDetails.vehicleId, "sales invoices"),
    (m.PaymentDetails.Vehicle, "payment vouchers"),
    (m.PurchaseDetails.vehicleId, "purchase invoices"),
]
NOT_NULL = ["ModelId", "EngineCapacityId", "Year", "PlateCodeId", "PlateNo", "RegistrationStartDate",
            "RegistrationExpiryDate", "InsurancePolicyId", "InsurancePolicyRecNo", "InsuranceExpDate",
            "InsuranceCompanyId", "InsuranceTypeId", "TCNoId", "TypeId", "FuelCapacity", "FuelCapacityUnitId",
            "ChasisNo", "EngineNo", "TransmissionId", "FuelTypeId", "ColourId", "SalikTag", "InitialKmRdg",
            "LatestKmRdg", "TariffGroupId", "StatusId"]


class _VehicleInput(APIModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("VHType", mode="before", check_fields=False)
    @classmethod
    def _fleet_no_as_text(cls, value):
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


class VehicleCreate(_VehicleInput):
    ModelId: int = Field(gt=0)
    EngineCapacityId: int = Field(gt=0)
    Year: int = Field(ge=1900, le=2100)
    PlateCodeId: int = Field(gt=0)
    PlateNo: str = Field(min_length=1, max_length=50)
    RegistrationStartDate: datetime
    RegistrationExpiryDate: datetime
    InsurancePolicyId: int = Field(gt=0)
    InsurancePolicyRecNo: int = Field(0, ge=0)
    InsuranceExpDate: datetime
    InsuranceCompanyId: int = Field(gt=0)
    InsuranceTypeId: int = Field(gt=0)
    TCNoId: int = Field(gt=0)
    TypeId: int = Field(gt=0)
    FuelCapacity: int = Field(ge=0)
    FuelCapacityUnitId: int = Field(gt=0)
    ChasisNo: str = Field(min_length=1, max_length=50)
    EngineNo: str = Field(min_length=1, max_length=50)
    TransmissionId: int = Field(gt=0)
    FuelTypeId: int = Field(gt=0)
    ColourId: int = Field(gt=0)
    SalikTag: str = Field(min_length=1, max_length=100)
    InitialKmRdg: int = Field(ge=0)
    LatestKmRdg: int | None = Field(None, ge=0)
    TariffGroupId: int = Field(gt=0)
    StatusId: int = Field(gt=0)
    CreatedBy: int | None = Field(None, description="Ignored: the signed-in user is recorded")
    LocationToRemove: str | None = None
    Remarks: str | None = None
    NextDueService: int | None = None
    AlertDate: datetime | None = None
    BranchId: int | None = Field(None, gt=0)
    LocId: int | None = Field(None, gt=0)
    FuelLevel: int | None = None
    VHType: str | None = Field(None, max_length=50, description="Fleet number")


class VehicleUpdate(_VehicleInput):
    ModelId: int | None = Field(None, gt=0)
    EngineCapacityId: int | None = Field(None, gt=0)
    Year: int | None = Field(None, ge=1900, le=2100)
    PlateCodeId: int | None = Field(None, gt=0)
    PlateNo: str | None = Field(None, min_length=1, max_length=50)
    RegistrationStartDate: datetime | None = None
    RegistrationExpiryDate: datetime | None = None
    InsurancePolicyId: int | None = Field(None, gt=0)
    InsurancePolicyRecNo: int | None = Field(None, ge=0)
    InsuranceExpDate: datetime | None = None
    InsuranceCompanyId: int | None = Field(None, gt=0)
    InsuranceTypeId: int | None = Field(None, gt=0)
    TCNoId: int | None = Field(None, gt=0)
    TypeId: int | None = Field(None, gt=0)
    FuelCapacity: int | None = Field(None, ge=0)
    FuelCapacityUnitId: int | None = Field(None, gt=0)
    ChasisNo: str | None = Field(None, min_length=1, max_length=50)
    EngineNo: str | None = Field(None, min_length=1, max_length=50)
    TransmissionId: int | None = Field(None, gt=0)
    FuelTypeId: int | None = Field(None, gt=0)
    ColourId: int | None = Field(None, gt=0)
    SalikTag: str | None = Field(None, min_length=1, max_length=100)
    InitialKmRdg: int | None = Field(None, ge=0)
    LatestKmRdg: int | None = Field(None, ge=0)
    TariffGroupId: int | None = Field(None, gt=0)
    StatusId: int | None = Field(None, gt=0)
    LastUpdatedBy: int | None = Field(None, description="Ignored: the signed-in user is recorded")
    LocationToRemove: str | None = None
    Remarks: str | None = None
    NextDueService: int | None = None
    AlertDate: datetime | None = None
    BranchId: int | None = Field(None, gt=0)
    LocId: int | None = Field(None, gt=0)
    FuelLevel: int | None = None
    VHType: str | None = Field(None, max_length=50)

    @model_validator(mode="after")
    def _no_null_required(self):
        for name in NOT_NULL:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class VehicleOut(APIModel):
    VehicleId: int
    ModelId: int | None = None
    EngineCapacityId: int | None = None
    Year: int | None = None
    PlateCodeId: int | None = None
    PlateNo: str | None = None
    RegistrationStartDate: datetime | None = None
    RegistrationExpiryDate: datetime | None = None
    InsurancePolicyId: int | None = None
    InsurancePolicyRecNo: int | None = None
    InsuranceExpDate: datetime | None = None
    InsuranceCompanyId: int | None = None
    InsuranceTypeId: int | None = None
    TCNoId: int | None = None
    TypeId: int | None = None
    FuelCapacity: int | None = None
    FuelCapacityUnitId: int | None = None
    ChasisNo: str | None = None
    EngineNo: str | None = None
    TransmissionId: int | None = None
    FuelTypeId: int | None = None
    ColourId: int | None = None
    SalikTag: str | None = None
    InitialKmRdg: int | None = None
    LatestKmRdg: int | None = None
    TariffGroupId: int | None = None
    StatusId: int | None = None
    CreatedBy: int | None = None
    CreatedDate: datetime | None = None
    LastUpdatedBy: int | None = None
    LastUpdatedDate: datetime | None = None
    LocationToRemove: str | None = None
    Remarks: str | None = None
    NextDueService: int | None = None
    AlertDate: datetime | None = None
    BranchId: int | None = None
    LocId: int | None = None
    FuelLevel: int | None = None
    VHType: str | None = None


class VehiclePage(APIModel):
    items: list[VehicleOut]
    total: int
    offset: int
    limit: int


def _query(q=None, plate_no=None, fleet_no=None):
    stmt = select(TABLE)
    if q:
        stmt = stmt.where(or_(*(TABLE.c[n].ilike(f"%{q}%") for n in ("PlateNo", "VHType", "ChasisNo", "EngineNo"))))
    if plate_no:
        stmt = stmt.where(TABLE.c.PlateNo.ilike(f"%{plate_no}%"))
    if fleet_no:
        stmt = stmt.where(TABLE.c.VHType.ilike(f"%{fleet_no}%"))
    return stmt


def _get(db: Session, vehicle_id: int) -> dict:
    row = db.execute(select(TABLE).where(TABLE.c.VehicleId == vehicle_id)).mappings().first()
    if row is None:
        raise NotFound("Vehicle not found")
    return dict(row)


def _validate(db: Session, values: dict, current: dict | None = None) -> None:
    for field, (model, column) in REFERENCES.items():
        if field in values and values[field] is not None:
            col = model.__table__.c[column]
            if db.scalar(select(col).where(col == values[field]).limit(1)) is None:
                raise BusinessRuleError(f"{field}: selected value {values[field]} does not exist")
    merged = {**(current or {}), **values}
    model_id, capacity_id = merged.get("ModelId"), merged.get("EngineCapacityId")
    if model_id and capacity_id and ("ModelId" in values or "EngineCapacityId" in values):
        cap = m.VtVehEngineCapacityMaster.__table__
        owner = db.scalar(select(cap.c.ModelId).where(cap.c.EngineCapacityId == capacity_id))
        if owner is not None and owner != model_id:
            raise BusinessRuleError("EngineCapacityId does not belong to the selected model")
    start, end = merged.get("RegistrationStartDate"), merged.get("RegistrationExpiryDate")
    if start and end and end < start:
        raise BusinessRuleError("RegistrationExpiryDate cannot be before RegistrationStartDate")


@router.get("/page", response_model=VehiclePage, dependencies=[VIEW])
def vehicles_page(db: DbSession, q: str | None = Query(None, max_length=200),
                  plate_no: str | None = Query(None, max_length=50), fleet_no: str | None = Query(None, max_length=50),
                  offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100)):
    stmt = _query(q, plate_no, fleet_no)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(TABLE.c.VehicleId).offset(offset).limit(limit)).mappings().all()
    return {"items": [dict(r) for r in rows], "total": total, "offset": offset, "limit": limit}


@router.get("", response_model=list[VehicleOut], dependencies=[VIEW])
def list_vehicles(db: DbSession, q: str | None = None, plate_no: str | None = None, fleet_no: str | None = None,
                  page: PageParams = Depends(page_params)):
    stmt = _query(q, plate_no, fleet_no).order_by(TABLE.c.VehicleId).offset(page.offset).limit(page.limit)
    return [dict(r) for r in db.execute(stmt).mappings()]


@router.get("/{vehicle_id}", response_model=VehicleOut, dependencies=[VIEW])
def get_vehicle(vehicle_id: int, db: DbSession):
    return _get(db, vehicle_id)


@router.post("", response_model=VehicleOut, status_code=status.HTTP_201_CREATED, dependencies=[SAVE])
def create_vehicle(body: VehicleCreate, db: DbSession, user: CurrentUserDep):
    values = body.model_dump()
    _validate(db, values)
    now = datetime.now()
    values.update(CreatedBy=user.userId, LastUpdatedBy=user.userId, CreatedDate=now, LastUpdatedDate=now)
    if values["LatestKmRdg"] is None:
        values["LatestKmRdg"] = values["InitialKmRdg"]
    vehicle_id = db.execute(insert(TABLE).values(**values)).inserted_primary_key[0]
    db.commit()
    return _get(db, vehicle_id)


def _update(vehicle_id: int, body: VehicleUpdate, db: Session, user) -> dict:
    current = _get(db, vehicle_id)
    values = body.model_dump(exclude_unset=True, exclude={"LastUpdatedBy"})
    _validate(db, values, current)
    values.update(LastUpdatedBy=user.userId, LastUpdatedDate=datetime.now())
    db.execute(update(TABLE).where(TABLE.c.VehicleId == vehicle_id).values(**values))
    db.commit()
    return _get(db, vehicle_id)


@router.patch("/{vehicle_id}", response_model=VehicleOut, dependencies=[SAVE], summary="Update the fields sent")
def patch_vehicle(vehicle_id: int, body: VehicleUpdate, db: DbSession, user: CurrentUserDep):
    return _update(vehicle_id, body, db, user)


@router.put("/{vehicle_id}", response_model=VehicleOut, dependencies=[SAVE], summary="Update the fields sent")
def put_vehicle(vehicle_id: int, body: VehicleUpdate, db: DbSession, user: CurrentUserDep):
    return _update(vehicle_id, body, db, user)


@router.delete("/{vehicle_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[DELETE])
def delete_vehicle(vehicle_id: int, db: DbSession):
    _get(db, vehicle_id)
    for column, label in USED_BY:
        if db.scalar(select(column).where(column == vehicle_id).limit(1)) is not None:
            raise Conflict(f"The vehicle is used in {label} and cannot be deleted")
    db.execute(TABLE.delete().where(TABLE.c.VehicleId == vehicle_id))
    db.commit()
