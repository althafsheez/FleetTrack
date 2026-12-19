"""Vehicle tariff groups and their rates (VT_Veh_TariffGroupMaster)."""
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import ConfigDict, Field, StringConstraints, create_model
from sqlalchemy import func, insert, select, update

from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.shared.deps import DbSession, require_privilege
from app.shared.schemas import APIModel

router = APIRouter(prefix="/vehicle-tariff-groups", tags=["Fleet: Tariffs"])
TABLE = m.VtVehTariffGroupMaster.__table__
RATE_FIELDS = [c.name for c in TABLE.columns if c.name not in ("TariffGroupId", "TariffGroupName")]
VIEW, SAVE, DELETE = (require_privilege("frmTariffGroup", a) for a in ("View", "Save", "Delete"))

Rate = Annotated[Decimal, Field(max_digits=18, decimal_places=2, ge=0, allow_inf_nan=False)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class TariffGroupIn(APIModel):
    model_config = ConfigDict(extra="forbid")
    TariffGroupName: Name


class TariffGroupOut(APIModel):
    TariffGroupId: int
    TariffGroupName: str


_strict = ConfigDict(extra="forbid")
TariffRatesUpdate = create_model("TariffRatesUpdate", __config__=_strict,
                                 **{f: (Rate | None, None) for f in RATE_FIELDS})
TariffGroupUpdate = create_model("TariffGroupUpdate", __config__=_strict,
                                 TariffGroupName=(Name | None, None), **{f: (Rate | None, None) for f in RATE_FIELDS})
TariffGroupDetail = create_model("TariffGroupDetail", __base__=TariffGroupOut,
                                 **{f: (Decimal | None, None) for f in RATE_FIELDS})
TariffRates = create_model("TariffRates", __base__=APIModel,
                           TariffGroupId=(int, ...), **{f: (Decimal | None, None) for f in RATE_FIELDS})


def _get(db, group_id: int) -> dict:
    row = db.execute(select(TABLE).where(TABLE.c.TariffGroupId == group_id)).mappings().first()
    if row is None:
        raise NotFound("Tariff group not found")
    return dict(row)


def _unique(db, name: str, exclude: int | None = None) -> None:
    stmt = select(TABLE.c.TariffGroupId).where(func.lower(TABLE.c.TariffGroupName) == name.lower())
    if exclude is not None:
        stmt = stmt.where(TABLE.c.TariffGroupId != exclude)
    if db.scalar(stmt) is not None:
        raise Conflict(f"Tariff group '{name}' already exists")


@router.get("", response_model=list[TariffGroupOut], dependencies=[VIEW], summary="All tariff groups")
def list_groups(db: DbSession):
    return [dict(r) for r in db.execute(select(TABLE.c.TariffGroupId, TABLE.c.TariffGroupName)
                                        .order_by(TABLE.c.TariffGroupName)).mappings()]


@router.get("/search", response_model=list[TariffGroupOut], dependencies=[VIEW])
def search_groups(db: DbSession, q: str = Query(..., min_length=1, max_length=100)):
    stmt = select(TABLE.c.TariffGroupId, TABLE.c.TariffGroupName).where(
        TABLE.c.TariffGroupName.contains(q, autoescape=True)).order_by(TABLE.c.TariffGroupName)
    return [dict(r) for r in db.execute(stmt).mappings()]


@router.get("/{group_id}", response_model=TariffGroupDetail, dependencies=[VIEW])
def get_group(group_id: int, db: DbSession):
    return _get(db, group_id)


@router.post("", response_model=TariffGroupDetail, status_code=status.HTTP_201_CREATED, dependencies=[SAVE])
def create_group(body: TariffGroupIn, db: DbSession):
    _unique(db, body.TariffGroupName)
    values = {"TariffGroupName": body.TariffGroupName, **{f: Decimal("0.00") for f in RATE_FIELDS}}
    group_id = db.execute(insert(TABLE).values(**values)).inserted_primary_key[0]
    db.commit()
    return _get(db, group_id)


@router.patch("/{group_id}", response_model=TariffGroupDetail, dependencies=[SAVE],
              summary="Rename and/or change rates (only the fields sent)")
def patch_group(group_id: int, body: TariffGroupUpdate, db: DbSession):  # type: ignore[valid-type]
    _get(db, group_id)
    values = body.model_dump(exclude_unset=True)
    if "TariffGroupName" in values:
        if values["TariffGroupName"] is None:
            raise BusinessRuleError("TariffGroupName cannot be null")
        _unique(db, values["TariffGroupName"], exclude=group_id)
    if values:
        db.execute(update(TABLE).where(TABLE.c.TariffGroupId == group_id).values(**values))
        db.commit()
    return _get(db, group_id)


@router.get("/{group_id}/rates", response_model=TariffRates, dependencies=[VIEW])
def get_rates(group_id: int, db: DbSession):
    return _get(db, group_id)


@router.patch("/{group_id}/rates", response_model=TariffRates, dependencies=[SAVE])
def patch_rates(group_id: int, body: TariffRatesUpdate, db: DbSession):  # type: ignore[valid-type]
    _get(db, group_id)
    values = body.model_dump(exclude_unset=True)
    if values:
        db.execute(update(TABLE).where(TABLE.c.TariffGroupId == group_id).values(**values))
        db.commit()
    return _get(db, group_id)


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[DELETE])
def delete_group(group_id: int, db: DbSession):
    _get(db, group_id)
    veh = m.VtVehVehicleMaster.__table__
    if db.scalar(select(veh.c.VehicleId).where(veh.c.TariffGroupId == group_id).limit(1)) is not None:
        raise Conflict("Vehicles use this tariff group; move them to another group first")
    db.execute(TABLE.delete().where(TABLE.c.TariffGroupId == group_id))
    db.commit()
