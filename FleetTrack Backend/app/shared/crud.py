"""Declarative CRUD for simple master tables.

The desktop app has dozens of small "master" forms (units, godowns, areas, routes, brands, …)
that all do the same thing: list, search, create with a unique name, edit, and refuse to delete a
row other records still use. ``CrudResource`` describes one such table; ``build_router`` turns it
into REST endpoints with request/response schemas derived from the model's columns.
"""

import datetime as dt
import decimal
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import APIRouter, Query, status
from pydantic import create_model
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import Conflict, NotFound
from app.shared.deps import DbSession, require_privilege
from app.shared.pagination import PageParams, page_params, paginate
from app.shared.schemas import APIModel, Page
from fastapi import Depends

AUDIT_COLUMNS = {"extraDate", "extra1", "extra2", "exatra1"}


@dataclass
class CrudResource:
    model: type
    path: str
    tag: str
    label: str
    name_field: str | None = None
    required: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    search_fields: tuple[str, ...] = ()
    form_name: str | None = None              # tbl_Privilege.formName; None = any signed-in user
    defaults: dict[str, Any] = field(default_factory=dict)
    in_use_by: tuple[Any, ...] = ()            # columns referencing this table's key
    protect_defaults: bool = True             # rows with isDefault=True cannot be deleted
    before_save: Callable[[Session, Any, bool], None] | None = None
    order_by: str | None = None

    @property
    def pk(self):
        return self.model.__mapper__.primary_key[0]

    def python_type(self, column) -> type:
        try:
            py = column.type.python_type
        except NotImplementedError:  # pragma: no cover
            return str
        return {dt.datetime: dt.datetime, decimal.Decimal: decimal.Decimal}.get(py, py)

    def editable_columns(self):
        for col in self.model.__table__.columns:
            if col.key == self.pk.key and col.autoincrement is True:
                continue
            if col.key in AUDIT_COLUMNS or col.key in self.exclude:
                continue
            yield col

    def schemas(self):
        name = self.model.__name__
        write_fields: dict[str, Any] = {}
        for col in self.editable_columns():
            py = self.python_type(col)
            not_null = not col.nullable and col.server_default is None and not col.primary_key
            if col.key in self.required or col.key == self.name_field or (not_null and col.key not in self.defaults):
                write_fields[col.key] = (py, ...)
            else:
                write_fields[col.key] = (Optional[py], self.defaults.get(col.key))
        write = create_model(f"{name}In", __base__=APIModel, **write_fields)
        read_fields = {col.key: (Optional[self.python_type(col)], None)
                       for col in self.model.__table__.columns if col.key not in AUDIT_COLUMNS}
        read = create_model(f"{name}Out", __base__=APIModel, **read_fields)
        return write, read


def _next_manual_id(db: Session, pk) -> int:
    return int(db.scalar(select(func.coalesce(func.max(pk), 0))) or 0) + 1


def _check_unique(db: Session, res: CrudResource, value, exclude_id=None) -> None:
    if not res.name_field or value is None:
        return
    col = getattr(res.model, res.name_field)
    stmt = select(res.pk).where(func.lower(col) == str(value).strip().lower())
    if exclude_id is not None:
        stmt = stmt.where(res.pk != exclude_id)
    if db.scalar(stmt) is not None:
        raise Conflict(f"{res.label} '{value}' already exists")


def build_router(res: CrudResource) -> APIRouter:
    Write, Read = res.schemas()
    router = APIRouter(prefix=res.path, tags=[res.tag])
    view = [require_privilege(res.form_name, "View")] if res.form_name else []
    save = [require_privilege(res.form_name, "Save")] if res.form_name else []
    remove = [require_privilege(res.form_name, "Delete")] if res.form_name else []

    def _get(db: Session, item_id):
        obj = db.get(res.model, item_id)
        if obj is None:
            raise NotFound(f"{res.label} {item_id} not found")
        return obj

    @router.get("", response_model=Page[Read], dependencies=view, summary=f"List {res.label.lower()}s")
    def list_items(db: DbSession, q: str | None = Query(None, description="Search text"),
                   page: PageParams = Depends(page_params)):
        stmt = select(res.model)
        fields = res.search_fields or ((res.name_field,) if res.name_field else ())
        if q and fields:
            stmt = stmt.where(or_(*(getattr(res.model, f).ilike(f"%{q}%") for f in fields)))
        order_col = getattr(res.model, res.order_by or res.name_field or res.pk.key)
        return paginate(db, stmt.order_by(order_col), page)

    @router.get("/{item_id}", response_model=Read, dependencies=view, summary=f"Get a {res.label.lower()}")
    def get_item(item_id: int, db: DbSession):
        return _get(db, item_id)

    @router.post("", response_model=Read, status_code=status.HTTP_201_CREATED, dependencies=save,
                 summary=f"Create a {res.label.lower()}")
    def create_item(body: Write, db: DbSession):  # type: ignore[valid-type]
        data = body.model_dump()
        _check_unique(db, res, data.get(res.name_field) if res.name_field else None)
        obj = res.model(**data)
        if res.pk.autoincrement is not True and getattr(obj, res.pk.key) is None:
            setattr(obj, res.pk.key, _next_manual_id(db, res.pk))
        if hasattr(obj, "extraDate"):
            obj.extraDate = dt.datetime.now()
        for col in ("extra1", "extra2"):
            if hasattr(obj, col) and getattr(obj, col) is None:
                setattr(obj, col, "")
        if res.before_save:
            res.before_save(db, obj, True)
        db.add(obj)
        db.commit()
        return obj

    @router.put("/{item_id}", response_model=Read, dependencies=save, summary=f"Update a {res.label.lower()}")
    def update_item(item_id: int, body: Write, db: DbSession):  # type: ignore[valid-type]
        obj = _get(db, item_id)
        data = body.model_dump(exclude={res.pk.key})
        _check_unique(db, res, data.get(res.name_field) if res.name_field else None, exclude_id=item_id)
        for key, value in data.items():
            setattr(obj, key, value)
        if hasattr(obj, "extraDate"):
            obj.extraDate = dt.datetime.now()
        if res.before_save:
            res.before_save(db, obj, False)
        db.commit()
        return obj

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=remove,
                   summary=f"Delete a {res.label.lower()}")
    def delete_item(item_id: int, db: DbSession):
        obj = _get(db, item_id)
        if res.protect_defaults and getattr(obj, "isDefault", False):
            raise Conflict(f"Default {res.label.lower()}s cannot be deleted")
        for column in res.in_use_by:
            if db.scalar(select(column).where(column == item_id).limit(1)) is not None:
                raise Conflict(f"{res.label} is in use ({column.class_.__tablename__}) and cannot be deleted")
        db.delete(obj)
        db.commit()

    return router
