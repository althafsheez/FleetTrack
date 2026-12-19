"""Engine, session factory and the request-scoped session dependency."""
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def build_engine(url=None, **kwargs) -> Engine:
    settings = get_settings()
    url = url or settings.sqlalchemy_url
    is_sqlite = str(url).startswith("sqlite")
    options = {"pool_pre_ping": True, "echo": settings.db_echo}
    if is_sqlite:
        options["connect_args"] = {"check_same_thread": False}
    elif str(url).startswith("mssql"):
        # fast_executemany speeds up the multi-row detail inserts vouchers make.
        options["fast_executemany"] = True
    options.update(kwargs)
    engine = create_engine(url, **options)
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One session per request. Services decide when to commit; anything left
    uncommitted when the request ends (including after an error) is rolled back."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()
