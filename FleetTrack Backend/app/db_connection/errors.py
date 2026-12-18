"""Translate database errors and roll back failed transactions."""
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError, SQLAlchemyError


@contextmanager
def database_errors(db):
    try:
        yield
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The operation conflicts with existing database constraints or references.") from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "Database operation failed. Check the current record before retrying or contact support.") from None
