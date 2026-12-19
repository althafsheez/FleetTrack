"""Create an empty local database with the legacy schema and demo reference data.

    python scripts/init_dev_db.py            # uses DATABASE_URL, default sqlite:///./balance_dev.db

Refuses to touch SQL Server: production uses the existing legacy database as it is.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import SessionLocal, engine  # noqa: E402
from app.db import models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.seed import seed  # noqa: E402

if engine.dialect.name == "mssql":
    sys.exit("Refusing to create tables on SQL Server. Point DATABASE_URL at a dev database.")
Base.metadata.create_all(engine)
with SessionLocal() as db:
    if db.get(models.User, 1) is None:
        seed(db)
        print("Seeded demo data. Sign in as admin / admin.")
print(f"Database ready: {engine.url}")
