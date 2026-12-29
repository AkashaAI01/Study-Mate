"""SQLite start-up: the journal mode comes from a setting, a lock is retried, and the
repair script turns a WAL database into one that opens on Azure Files."""

import importlib.util
import shutil
import sqlite3
from pathlib import Path

import pytest

from backend import database
from backend.database import make_engine


def _load_script(name: str):
    """Load scripts/<name>.py by its path. The scripts folder is not a package, so a
    normal import would be flagged by the editor (and needs a sys.path trick)."""
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fix_sqlite_wal = _load_script("fix_sqlite_wal")


def mode_of(path) -> str:
    with sqlite3.connect(path) as db:
        return db.execute("PRAGMA journal_mode").fetchone()[0]


def test_the_default_journal_mode_is_delete_which_works_on_azure_files(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'a.db'}")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "delete"
    engine.dispose()


def test_a_wrong_journal_mode_is_refused(tmp_path):
    with pytest.raises(ValueError):
        make_engine(f"sqlite:///{tmp_path / 'a.db'}", journal_mode="x; DROP TABLE t")


def test_a_locked_database_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr(database.time, "sleep", lambda _s: None)
    calls = []

    class Cursor:
        def execute(self, sql):
            calls.append(sql)
            if sql.startswith("PRAGMA journal_mode") and len(calls) < 4:
                raise sqlite3.OperationalError("locking protocol")

        def close(self):
            pass

    class Conn:
        def cursor(self):
            return Cursor()

    database._apply_sqlite_settings(Conn(), "DELETE")
    assert calls.count("PRAGMA journal_mode=DELETE") == 3


def test_a_lock_that_never_clears_stops_start_up_with_a_clear_error(monkeypatch, caplog):
    monkeypatch.setattr(database.time, "sleep", lambda _s: None)

    class Cursor:
        def execute(self, sql):
            if sql.startswith("PRAGMA journal_mode"):
                raise sqlite3.OperationalError("locking protocol")

        def close(self):
            pass

    class Conn:
        def cursor(self):
            return Cursor()

    with pytest.raises(sqlite3.OperationalError):
        database._apply_sqlite_settings(Conn(), "DELETE")
    assert "fix_sqlite_wal.py" in caplog.text


def test_the_repair_script_keeps_data_that_was_only_in_the_wal_file(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    db = sqlite3.connect(live / "study_mate.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute("CREATE TABLE g (id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO g (name) VALUES ('before'), ('after')")
    db.commit()
    copy = tmp_path / "copy"  # what you download while the app crashed: db + wal (+ shm)
    copy.mkdir()
    for suffix in ("", "-wal", "-shm"):
        part = live / f"study_mate.db{suffix}"
        if part.exists():
            shutil.copy2(part, copy / part.name)
    db.close()
    assert (copy / "study_mate.db-wal").stat().st_size > 0

    fixed = tmp_path / "fixed.db"
    assert fix_sqlite_wal.repair(copy / "study_mate.db", fixed) == 1
    assert mode_of(fixed) == "delete"
    assert not Path(str(fixed) + "-wal").exists()
    with sqlite3.connect(fixed) as out:
        assert [r[0] for r in out.execute("SELECT name FROM g ORDER BY id")] == ["before", "after"]
    assert mode_of(copy / "study_mate.db") == "wal"  # the original copy is untouched