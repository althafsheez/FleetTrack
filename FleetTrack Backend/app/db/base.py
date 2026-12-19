"""Declarative base and portable column types shared by every model."""
from sqlalchemy import BigInteger, Integer, MetaData, Numeric
from sqlalchemy.orm import DeclarativeBase

# Legacy keys are numeric(18,0) in SQL Server. BigInteger reads/writes them as ints, and the
# SQLite variant keeps "INTEGER PRIMARY KEY" autoincrement working in tests.
LegacyId = BigInteger().with_variant(Integer(), "sqlite")

# SQL Server MONEY has 4 decimal places.
Money = Numeric(19, 4)


class Base(DeclarativeBase):
    metadata = MetaData()
