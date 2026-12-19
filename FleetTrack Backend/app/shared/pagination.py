from dataclasses import dataclass

from fastapi import Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class PageParams:
    offset: int
    limit: int


def page_params(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
) -> PageParams:
    return PageParams(offset=offset, limit=limit)


def paginate(db: Session, stmt: Select, params: PageParams, *, scalars: bool = True) -> dict:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page_stmt = stmt.offset(params.offset).limit(params.limit)
    result = db.execute(page_stmt)
    items = result.scalars().all() if scalars else [dict(r) for r in result.mappings().all()]
    return {"items": items, "total": total, "offset": params.offset, "limit": params.limit}
