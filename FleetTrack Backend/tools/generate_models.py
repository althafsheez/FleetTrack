"""Regenerate app/db/models/*.py from a sqlacodegen dump of the legacy MSSQL database.

Usage:
    sqlacodegen mssql+pyodbc://... > legacy_models.py      # or reuse FleetTrack's generated file
    python tools/generate_models.py legacy_models.py

The output is portable SQLAlchemy 2.0 ORM code: collations are dropped, MSSQL-only types
are mapped to generic ones, and every numeric(18,0) key becomes an int-typed ``LegacyId`` so
the same models run against SQL Server in production and SQLite in tests.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from collections import defaultdict
from pathlib import Path

from sqlalchemy import (BigInteger, Boolean, DateTime, Integer, LargeBinary, Numeric, String,
                        Unicode)
from sqlalchemy.sql.sqltypes import NCHAR, NVARCHAR, VARCHAR, CHAR, Date, Float

OUT_DIR = Path(__file__).resolve().parents[1] / "app" / "db" / "models"

SKIP = {"sysdiagrams"}

# Columns whose live definition differs from the schema dump the generator reads. tbl_User.password
# was widened from VARCHAR(50) to VARCHAR(255) for PBKDF2 hashes (approved schema change, Dec 2026).
COLUMN_OVERRIDES = {("tbl_User", "password"): "String(255)"}

DOMAINS: list[tuple[str, str, list[str]]] = [
    ("system", "Users, roles, privileges, company, financial years, settings, numbering.", [
        r"^tbl_(User|Role|Privilege|Company|CompanyPath|FinancialYear.*|Settings.*|VoucherType.*|SuffixPrefix|QuickLaunchItems|Reminder|Months|MainMenu|SubMenu|Form.*|Master.*|Details.*|Fields.*)$",
        r"^Options$",
    ]),
    ("accounts", "Chart of accounts, ledger postings, bill-wise party balances, currencies.", [
        r"^tbl_(AccountGroup|AccountLedger|LedgerPosting|PartyBalance|Currency|ExchangeRate|Area|Route|Emirate|Nationality|BankReconciliation|Budget.*|PaymentMode|CreditCardType|CustomerType|Branch)$",
    ]),
    ("vouchers", "Accounting vouchers: journal, payment, receipt, contra, PDC, credit/debit notes.", [
        r"^tbl_(Journal|Payment|Receipt|Contra|PDC|CreditNote|DebitNote)(Master|Details|PayableMaster|ReceivableMaster|ClearanceMaster)$",
        r"^tbl_AdditionalCost$",
    ]),
    ("inventory", "Products, units, godowns, batches, prices, taxes and stock movements.", [
        r"^tbl_(Product|ProductGroup|Brand|Size|ModelNo|Unit|UnitConvertion|Godown|Rack|Batch|PriceList|PricingLevel|StandardRate|StockPosting|StockJournal.*|PhysicalStock.*|Tax|TaxDetails|Counter|Bom|BarcodeSettings)$",
    ]),
    ("sales", "Sales invoices, returns, quotations, delivery notes.", [
        r"^tbl_(Sales.*|DeliveryNote.*)$", r"^Staging_Invoice_.*$",
    ]),
    ("purchase", "Purchase invoices and purchase orders.", [r"^tbl_Purchase.*$"]),
    ("payroll", "Employees, salary packages, attendance, advances and salary vouchers.", [
        r"^tbl_(Employee|Designation|PayHead|SalaryPackage.*|MonthlySalary.*|SalaryVoucher.*|DailySalaryVoucher.*|DailyAttendance.*|AdvancePayment|BonusDeduction|Holiday)$",
    ]),
    ("assets", "Fixed assets, depreciation, vehicle finance and prepayments.", [
        r"^tbl_(FixedAsset.*|Finance.*|Prepayment.*)$",
    ]),
    ("fleet", "Vehicle tracking (VT_*), contracts, tariffs, traffic fines and Salik tolls.", [
        r"^VT_.*$", r"^(Traffic_Fine|Salik_.*|INSALIK|Plate_Category|UnregisteredVehicle|Events)$",
        r"^tbl_(VehicleContractType|CustomerTariff|DrivingLicenseType|VisaType)$",
    ]),
]


def domain_for(name: str) -> str:
    for domain, _doc, patterns in DOMAINS:
        if any(re.match(p, name) for p in patterns):
            return domain
    return "misc"


def class_name(table: str) -> str:
    base = table[4:] if table.startswith("tbl_") else table
    if table.startswith("VT_"):
        base = "Vt_" + table[3:]
    parts = re.split(r"[_\s]+", base)
    return "".join(p[:1].upper() + p[1:] for p in parts if p)


def is_key_numeric(col) -> bool:
    t = col.type
    return isinstance(t, Numeric) and not isinstance(t, Float) and (t.scale in (0, None)) and t.precision in (18, None)


def type_expr(col) -> tuple[str, str]:
    """Return (sqlalchemy type expression, python annotation)."""
    t = col.type
    tname = type(t).__name__.upper()
    if tname == "MONEY":
        return "Money", "decimal.Decimal"
    if tname == "IMAGE" or isinstance(t, LargeBinary):
        return "LargeBinary", "bytes"
    if isinstance(t, Boolean):
        return "Boolean", "bool"
    if isinstance(t, (DateTime, Date)):
        return "DateTime", "datetime.datetime"
    if isinstance(t, BigInteger):
        return "BigInteger", "int"
    if isinstance(t, Integer):
        return "Integer", "int"
    if isinstance(t, Numeric):
        if is_key_numeric(col):
            return "LegacyId", "int"
        return f"Numeric({t.precision or 18}, {t.scale or 0})", "decimal.Decimal"
    if isinstance(t, (Unicode, NVARCHAR, NCHAR)):
        return (f"Unicode({t.length})" if t.length else "Unicode"), "str"
    if isinstance(t, (String, VARCHAR, CHAR)):
        return (f"String({t.length})" if t.length else "String"), "str"
    raise TypeError(f"Unmapped type {t!r} on {col}")


def default_expr(col) -> str | None:
    sd = col.server_default
    if sd is None:
        return None
    raw = str(getattr(sd, "arg", "")).strip()
    inner = raw
    while inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1].strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", inner):
        return f'text("{inner}")'
    if inner.lower() == "getdate()":
        return "func.current_timestamp()"
    if re.fullmatch(r"'[^']*'", inner):
        return f'text("{inner}")'
    return None


def has_identity(col) -> bool:
    return col.identity is not None or (col.primary_key and col.autoincrement is True)


def render_class(table) -> str:
    pk_cols = [c.name for c in table.primary_key.columns]
    lines = [f"class {class_name(table.name)}(Base):", f"    __tablename__ = {table.name!r}", ""]
    for col in table.columns:
        texpr, ann = type_expr(col)
        texpr = COLUMN_OVERRIDES.get((table.name, col.name), texpr)
        args = [texpr]
        if col.name in pk_cols:
            args.append("primary_key=True")
            if col.identity is not None and len(pk_cols) == 1:
                args.append("autoincrement=True")
            else:
                args.append("autoincrement=False")
        elif col.identity is not None:
            # Server-generated; Identity() keeps it out of INSERTs (left nullable for SQLite tests).
            args.extend(["Identity()", "nullable=True"])
        elif not col.nullable:
            args.append("nullable=False")
        d = default_expr(col)
        if d:
            args.append(f"server_default={d}")
        attr = col.name if col.name.isidentifier() else re.sub(r"\W", "_", col.name)
        if attr != col.name:
            args.insert(0, repr(col.name))
        optional = col.nullable and col.name not in pk_cols
        annotation = f"Mapped[Optional[{ann}]]" if optional else f"Mapped[{ann}]"
        lines.append(f"    {attr}: {annotation} = mapped_column({', '.join(args)})")
    return "\n".join(lines)


def render_table(table) -> str:
    var = "t_" + re.sub(r"\W", "_", table.name)
    out = [f"{var} = Table(", f"    {table.name!r},", "    Base.metadata,"]
    for col in table.columns:
        texpr, _ = type_expr(col)
        # Identity columns are filled by SQL Server; leave them nullable so SQLite tests can insert.
        extra = "" if (col.nullable or col.identity is not None) else ", nullable=False"
        d = default_expr(col)
        if d:
            extra += f", server_default={d}"
        out.append(f"    Column({col.name!r}, {texpr}{extra}),")
    out.append(")")
    return "\n".join(out)


HEADER = '''"""{doc}

Generated by tools/generate_models.py from the legacy database schema. Do not hand-edit;
regenerate instead. Table and column names match SQL Server exactly.
"""
from __future__ import annotations

import datetime
import decimal
from typing import Optional

from sqlalchemy import (BigInteger, Boolean, Column, DateTime, Identity, Integer, LargeBinary, Numeric,
                        String, Table, Unicode, func, text)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, LegacyId, Money

'''


def main(src: str) -> None:
    spec = importlib.util.spec_from_file_location("legacy_models", src)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    grouped: dict[str, list] = defaultdict(list)
    for table in sorted(module.Base.metadata.tables.values(), key=lambda t: t.name.lower()):
        if table.name in SKIP:
            continue
        grouped[domain_for(table.name)].append(table)

    docs = {d: doc for d, doc, _ in DOMAINS}
    docs["misc"] = "Legacy tables that do not belong to a business domain."
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    exports: list[tuple[str, list[str]]] = []
    for domain, tables in grouped.items():
        blocks, names = [], []
        for table in tables:
            if table.primary_key.columns:
                blocks.append(render_class(table)); names.append(class_name(table.name))
            else:
                blocks.append(render_table(table)); names.append("t_" + re.sub(r"\W", "_", table.name))
        body = HEADER.format(doc=docs[domain]) + "\n\n\n".join(blocks) + "\n"
        (OUT_DIR / f"{domain}.py").write_text(body)
        exports.append((domain, names))

    init = ['"""All ORM models. Import from here: ``from app.db.models import AccountLedger``."""']
    all_names = []
    for domain, names in sorted(exports):
        init.append(f"from app.db.models.{domain} import (  # noqa: F401")
        init.extend(f"    {n}," for n in names)
        init.append(")")
        all_names.extend(names)
    init.append("")
    init.append("__all__ = [" + ", ".join(repr(n) for n in all_names) + "]")
    (OUT_DIR / "__init__.py").write_text("\n".join(init) + "\n")
    print({d: len(n) for d, n in exports})


if __name__ == "__main__":
    main(sys.argv[1])
