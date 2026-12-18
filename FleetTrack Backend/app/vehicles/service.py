from datetime import datetime, timezone
from fastapi import HTTPException
from app.db_connection.errors import database_errors
from . import repository as repo

def get_vehicle(db, vehicle_id):
    with database_errors(db):
        result = repo.get_vehicle(db, vehicle_id)
        if result is None:
            raise HTTPException(404, "Vehicle not found")
        return result


def list_vehicles(db, **filters):
    with database_errors(db):
        return repo.list_vehicles(db, **filters)


def get_vehicles_page(db, **filters):
    with database_errors(db):
        items, total = repo.get_vehicles_page(db, **filters)
        return {"items": items, "total": total, "offset": filters["offset"], "limit": filters["limit"]}


def create_vehicle(db, payload):
    values = payload.model_dump()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    values.update(CreatedDate=now, LastUpdatedDate=now, LastUpdatedBy=values["CreatedBy"])
    if values["LatestKmRdg"] is None:
        values["LatestKmRdg"] = values["InitialKmRdg"]
    with database_errors(db):
        vehicle_id = repo.create_vehicle(db, values)
        result = repo.get_vehicle(db, vehicle_id)
        db.commit()
        return result


def update_vehicle(db, vehicle_id, payload):
    with database_errors(db):
        get_vehicle(db, vehicle_id)
        values = payload.model_dump(exclude_unset=True)
        values["LastUpdatedDate"] = datetime.now(timezone.utc).replace(tzinfo=None)
        repo.update_vehicle(db, vehicle_id, values)
        result = repo.get_vehicle(db, vehicle_id)
        db.commit()
        return result


def delete_vehicle(db, vehicle_id):
    with database_errors(db):
        get_vehicle(db, vehicle_id)
        repo.delete_vehicle(db, vehicle_id)
        db.commit()
