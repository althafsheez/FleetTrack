"""Declarative base and portable column types shared by every model."""
from decimal import Decimal

from sqlalchemy import BigInteger, Integer, MetaData, Numeric
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


class _LegacyIdType(TypeDecorator):
    """numeric(18,0) keys of the legacy schema.

    pyodbc returns SQL Server numeric values as Decimal; this type hands them to Python as int so ids
    serialise, compare and hash like ints everywhere (session tokens, JSON, dict keys)."""

    impl = BigInteger
    cache_ok = True

    @property
    def python_type(self):
        return int

    def load_dialect_impl(self, dialect):
        # SQLite only auto-increments "INTEGER PRIMARY KEY".
        return dialect.type_descriptor(Integer() if dialect.name == "sqlite" else BigInteger())

    def process_bind_param(self, value, dialect):
        if isinstance(value, Decimal):
            return int(value)
        return value

    def process_result_value(self, value, dialect):
        if isinstance(value, Decimal):
            return int(value)
        return value


LegacyId = _LegacyIdType()

# SQL Server MONEY has 4 decimal places.
Money = Numeric(19, 4)


class Base(DeclarativeBase):
    metadata = MetaData()
