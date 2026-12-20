import importlib
import logging
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import settings

logger = logging.getLogger(__name__)

# WAL does not work on network drives such as an Azure Files mount, so the default is the
# classic DELETE mode. Use WAL only when the database is on a local disk.
JOURNAL_MODES = {"DELETE", "TRUNCATE", "WAL"}
LOCK_RETRIES = 10  # a new revision can start while the old one still holds the file
LOCK_RETRY_SECONDS = 3


class Base(DeclarativeBase):
    """Parent class of every database table."""


def _apply_sqlite_settings(dbapi_connection, journal_mode: str) -> None:
    """Busy timeout and journal mode for one new SQLite connection. A lock error is
    retried for about 30 seconds (the old container may still be shutting down)."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=30000")
        for attempt in range(1, LOCK_RETRIES + 1):
            try:
                cursor.execute(f"PRAGMA journal_mode={journal_mode}")
                return
            except sqlite3.OperationalError as err:
                if attempt == LOCK_RETRIES:
                    logger.error(
                        "SQLite could not set journal_mode=%s (%s). If the database is "
                        "on an Azure Files share and was used in WAL mode, convert it "
                        "once with scripts/fix_sqlite_wal.py.",
                        journal_mode,
                        err,
                    )
                    raise
                logger.warning(
                    "SQLite is locked (%s); retry %d/%d", err, attempt, LOCK_RETRIES
                )
                time.sleep(LOCK_RETRY_SECONDS)
    finally:
        cursor.close()


def make_engine(url: str, journal_mode: str | None = None) -> Engine:
    if url.startswith("sqlite"):
        mode = (journal_mode or settings.sqlite_journal_mode).upper()
        if mode not in JOURNAL_MODES:
            raise ValueError(f"SQLITE_JOURNAL_MODE must be one of {sorted(JOURNAL_MODES)}")
        engine = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 30}
        )
        if engine.url.database and engine.url.database != ":memory:":

            @event.listens_for(engine, "connect")
            def _sqlite_settings(dbapi_connection, _record):
                _apply_sqlite_settings(dbapi_connection, mode)

        return engine
    return create_engine(url)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db(target: Engine = engine) -> None:
    """Create any missing tables. Safe to call on every start."""
    importlib.import_module("backend.models")  # importing it registers every table

    database = target.url.database
    if (
        target.url.get_backend_name() == "sqlite"
        and database
        and database != ":memory:"
    ):
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(target)
    add_missing_columns(target)


def add_missing_columns(target: Engine) -> None:
    """A tiny stand-in for migrations: give an older SQLite file the columns
    that newer code expects. (Alembic replaces this in version 1.1.)"""
    if target.url.get_backend_name() != "sqlite":
        return
    inspector = inspect(target)
    with target.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing or column.primary_key:
                    continue
                kind = column.type.compile(target.dialect)
                default = ""
                if column.default is not None and getattr(
                    column.default, "is_scalar", False
                ):
                    value = column.default.arg
                    default = f" DEFAULT {int(value) if isinstance(value, bool) else repr(value)}"
                connection.execute(
                    text(
                        f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}{default}'
                    )
                )


@contextmanager
def session_scope(factory: sessionmaker = SessionLocal) -> Iterator[Session]:
    """One database session: commit if all went well, roll back on error."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()