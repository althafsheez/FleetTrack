"""Files attached to vehicles (VT_Veh_VehicleDocuments) and contracts (VT_ContractDocuments).

The tables only hold the file's name, type and description, so the files live on disk under
UPLOAD_DIR/<vehicles|contracts>/<id>/. FileName stores the name on disk ("<random>_<original>").
"""
import re
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, insert, select

from app.core.config import get_settings
from app.core.exceptions import BusinessRuleError, NotFound
from app.db import models as m
from app.shared.deps import DbSession, require_privilege

router = APIRouter(tags=["Documents"])

ALLOWED = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".doc", ".docx", ".xls", ".xlsx", ".txt"}
VEHICLE_DOCS = m.t_VT_Veh_VehicleDocuments
CONTRACT_DOCS = m.VtContractDocuments.__table__
KINDS = {
    "vehicles": (VEHICLE_DOCS, "VehicleId", m.VtVehVehicleMaster, "frmVehicleMaster"),
    "contracts": (CONTRACT_DOCS, "ContractId", m.VtContractMaster, "frmVehicleContract"),
}


def _safe_name(name: str) -> str:
    base = Path(name or "file").name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .") or "file"
    return base[-150:]


def _folder(kind: str, owner_id: int) -> Path:
    return Path(get_settings().upload_dir).resolve() / kind / str(owner_id)


def _next_id(db, table) -> dict:
    """VT_Veh_VehicleDocuments.Id is an identity column on SQL Server but not a key, so other
    databases need it filled in."""
    if db.get_bind().dialect.name == "mssql":
        return {}
    return {"Id": int(db.scalar(select(func.coalesce(func.max(table.c.Id), 0)))) + 1}


def _owner(db, kind: str, owner_id: int):
    if kind not in KINDS:
        raise NotFound("Unknown document owner")
    table, fk, model, _ = KINDS[kind]
    if db.get(model, owner_id) is None:
        raise NotFound(f"{kind[:-1].title()} {owner_id} not found")
    return table, fk


def _out(row) -> dict:
    stored = row["FileName"] or ""
    return {"id": row["Id"], "fileName": stored.split("_", 1)[-1], "fileType": row["FileType"],
            "description": row["Description"]}


def _routes(kind: str):
    _, _, _, form = KINDS[kind]
    view, save, remove = (require_privilege(form, a) for a in ("View", "Save", "Delete"))
    base = f"/{kind}/{{owner_id}}/documents"

    @router.get(base, dependencies=[view], name=f"list_{kind}_documents")
    def list_docs(owner_id: int, db: DbSession):
        table, fk = _owner(db, kind, owner_id)
        rows = db.execute(select(table).where(table.c[fk] == owner_id).order_by(table.c.Id)).mappings()
        return [_out(r) for r in rows]

    @router.post(base, status_code=status.HTTP_201_CREATED, dependencies=[save], name=f"upload_{kind}_document")
    async def upload(owner_id: int, db: DbSession, file: UploadFile = File(...), description: str = Form("")):
        table, fk = _owner(db, kind, owner_id)
        name = _safe_name(file.filename)
        if Path(name).suffix.lower() not in ALLOWED:
            raise BusinessRuleError(f"File type not allowed; use one of {', '.join(sorted(ALLOWED))}")
        limit = get_settings().max_upload_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise BusinessRuleError(f"Files can be at most {get_settings().max_upload_mb} MB")
        stored = f"{secrets.token_hex(6)}_{name}"
        if len(stored) > 200:
            stored = stored[:200]
        folder = _folder(kind, owner_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / stored).write_bytes(data)
        values = {fk: owner_id, "FileName": stored, "FileType": (file.content_type or "")[:200],
                  "Description": description[:200], "TempId": 0, **_next_id(db, table)}
        try:
            result = db.execute(insert(table).values(**values))
            db.commit()
        except Exception:
            (folder / stored).unlink(missing_ok=True)
            raise
        doc_id = values.get("Id") or (result.inserted_primary_key[0] if result.inserted_primary_key else None)
        if doc_id is None:  # identity without a key on SQL Server
            doc_id = db.scalar(select(table.c.Id).where(table.c.FileName == stored))
        return {"id": doc_id, "fileName": name, "fileType": values["FileType"], "description": values["Description"]}

    @router.get(base + "/{doc_id}", response_class=FileResponse, dependencies=[view], name=f"download_{kind}_document")
    def download(owner_id: int, doc_id: int, db: DbSession):
        table, fk = _owner(db, kind, owner_id)
        row = db.execute(select(table).where(table.c[fk] == owner_id, table.c.Id == doc_id)).mappings().first()
        if row is None:
            raise NotFound("Document not found")
        path = _folder(kind, owner_id) / Path(row["FileName"] or "").name
        if not path.is_file():
            raise NotFound("The file is missing from the upload folder")
        return FileResponse(path, media_type=row["FileType"] or "application/octet-stream", filename=_out(row)["fileName"])

    @router.delete(base + "/{doc_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[remove],
                   name=f"delete_{kind}_document")
    def remove_doc(owner_id: int, doc_id: int, db: DbSession):
        table, fk = _owner(db, kind, owner_id)
        row = db.execute(select(table).where(table.c[fk] == owner_id, table.c.Id == doc_id)).mappings().first()
        if row is None:
            raise NotFound("Document not found")
        db.execute(delete(table).where(table.c[fk] == owner_id, table.c.Id == doc_id))
        db.commit()
        (_folder(kind, owner_id) / Path(row["FileName"] or "").name).unlink(missing_ok=True)


for _kind in KINDS:
    _routes(_kind)
