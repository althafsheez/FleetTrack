"""Tests run the real app against an in-memory SQLite copy of the legacy schema."""
import os
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SESSION_SECRET", "test-secret-test-secret-test-secret-123")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.database import get_db  # noqa: E402
from app.db import models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.seed import seed  # noqa: E402
from app.main import create_app  # noqa: E402

YEAR = datetime.now().year


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine):
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as s:
        seed(s, year=YEAR)
    with Session() as s:
        yield s


@pytest.fixture()
def app(engine, db):
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        s = Session()
        try:
            yield s
        finally:
            s.rollback()
            s.close()

    application = create_app()
    application.dependency_overrides[get_db] = _get_db
    return application


@pytest.fixture()
def anon(app):
    return TestClient(app, base_url="http://testserver")


@pytest.fixture()
def client(app):
    c = TestClient(app, base_url="http://testserver")
    r = c.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"})
    assert r.status_code == 200, r.text
    return c


def day(month: int, d: int) -> str:
    return datetime(YEAR, month, d, 10, 0).isoformat()
