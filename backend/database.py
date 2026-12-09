import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import settings


class Base(DeclarativeBase):
    """Parent class of every database table."""


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        engine = create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 30}
        )
        if engine.url.database and engine.url.database != ":memory:":

            @event.listens_for(engine, "connect")
            def _sqlite_settings(dbapi_connection, _record):
                # Many group messages are written at the same moment: WAL lets readers
                # and one writer work together, and a busy timeout waits instead of failing.
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=30000")
                cursor.close()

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