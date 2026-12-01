import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import settings


class Base(DeclarativeBase):
    """Parent class of every database table."""


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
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
