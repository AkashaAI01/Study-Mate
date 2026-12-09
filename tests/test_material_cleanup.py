"""Old material records are removed safely; everything else is left alone."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from backend.database import init_db, make_engine, session_scope
from backend.materials.embeddings import HashingEmbedder
from backend.materials.pdf_reader import chunk_pages, read_pdf
from backend.materials.retrieval import VectorStore
from backend.models.material import Material, MaterialGroup
from backend.services import material_cleanup as cleanup
from tests.helpers import make_pdf

ROOT = Path(__file__).resolve().parent.parent

# The database exactly as it looked BEFORE this update (no book_code or chat_enabled).
OLD_SCHEMA = """
CREATE TABLE materials (
    id INTEGER NOT NULL, title VARCHAR NOT NULL, subject VARCHAR NOT NULL,
    material_type VARCHAR NOT NULL, original_name VARCHAR NOT NULL, stored_name VARCHAR NOT NULL,
    checksum VARCHAR NOT NULL, pages INTEGER NOT NULL, chunk_count INTEGER NOT NULL,
    status VARCHAR NOT NULL, uploader VARCHAR NOT NULL, created_at DATETIME NOT NULL,
    PRIMARY KEY (id), UNIQUE (checksum));
CREATE TABLE material_groups (
    material_id INTEGER NOT NULL, group_id VARCHAR NOT NULL,
    PRIMARY KEY (material_id, group_id), FOREIGN KEY(material_id) REFERENCES materials (id));
CREATE TABLE group_settings (
    group_id VARCHAR NOT NULL, bot_enabled BOOLEAN NOT NULL, sticker_protection BOOLEAN NOT NULL,
    group_status_protection BOOLEAN NOT NULL, ask_enabled BOOLEAN NOT NULL,
    updated_at DATETIME NOT NULL, PRIMARY KEY (group_id));
CREATE TABLE group_warnings (
    group_id VARCHAR NOT NULL, user_id VARCHAR NOT NULL, kind VARCHAR NOT NULL,
    count INTEGER NOT NULL, PRIMARY KEY (group_id, user_id, kind));
CREATE TABLE audit_logs (
    id INTEGER NOT NULL, timestamp DATETIME NOT NULL, group_id VARCHAR NOT NULL,
    actor VARCHAR NOT NULL, action VARCHAR NOT NULL, target VARCHAR NOT NULL,
    outcome VARCHAR NOT NULL, PRIMARY KEY (id));
"""


def make_old_database(path: Path) -> None:
    now = "2025-01-01 00:00:00"
    with sqlite3.connect(path) as db:
        db.executescript(OLD_SCHEMA)
        for number, kind in enumerate(("notes", "assignment", "past_paper"), start=1):
            db.execute(
                "INSERT INTO materials VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    number,
                    f"Old {kind}",
                    "X",
                    kind,
                    "o.pdf",
                    f"stored{number}.pdf",
                    f"sum{number}",
                    3,
                    2,
                    "indexed",
                    "owner",
                    now,
                ),
            )
            db.execute("INSERT INTO material_groups VALUES (?,?)", (number, "g1@g.us"))
            db.execute("INSERT INTO material_groups VALUES (?,?)", (number, "g2@g.us"))
        db.execute("INSERT INTO group_settings VALUES ('g1@g.us',1,1,0,1,?)", (now,))
        db.execute("INSERT INTO group_warnings VALUES ('g1@g.us','u1','sticker',2)")
        db.execute(
            "INSERT INTO audit_logs VALUES (1,?,'g1@g.us','owner','bot_on','','ok')",
            (now,),
        )


@pytest.fixture
def old_db(tmp_path):
    path = tmp_path / "study_mate.db"
    make_old_database(path)
    engine = make_engine(f"sqlite:///{path}")
    init_db(engine)  # what happens when the new code starts on the old database
    yield path, engine, sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def test_starting_the_new_code_adds_the_new_columns_without_losing_data(old_db):
    _, engine, sessions = old_db
    columns = {c["name"] for c in inspect(engine).get_columns("materials")}
    assert "book_code" in columns
    assert {"chat_messages", "member_names"} <= set(inspect(engine).get_table_names())  # new tables
    assert "chat_enabled" in {
        c["name"] for c in inspect(engine).get_columns("group_settings")
    }
    assert cleanup.table_counts(engine)["materials"] == 3
    with sessions() as session:  # old rows can still be read, with sensible defaults
        old = session.query(Material).first()
        assert old.book_code == "" and old.material_type == "notes"
        row = session.execute(
            text("SELECT chat_enabled, ask_enabled FROM group_settings")
        ).one()
        assert tuple(row) == (0, 1)  # AI Chat starts OFF; the old setting is kept
        timer = session.execute(
            text(
                "SELECT timer_enabled, timer_close, timer_open, timer_phase, timer_failures "
                "FROM group_settings"
            )
        ).one()
        assert tuple(timer) == (0, "23:00", "07:00", "", 0)  # the timer starts OFF


def test_the_foreign_key_is_found(old_db):
    _, engine, _ = old_db
    assert "material_groups.material_id -> materials.id" in cleanup.foreign_keys(engine)


def test_the_plan_lists_only_old_category_records(old_db):
    _, _, sessions = old_db
    with session_scope(sessions) as session:
        plan = cleanup.plan_cleanup(session)
        assert [m.material_type for m in plan.materials] == [
            "notes",
            "assignment",
            "past_paper",
        ]
        assert plan.mapping_rows == 6
        # a record in a NEW category must never be planned for deletion
        session.add(
            Material(
                title="New",
                material_type="handouts",
                stored_name="n.pdf",
                checksum="new",
                status="indexed",
                book_code="CS101",
            )
        )
    with session_scope(sessions) as session:
        assert len(cleanup.plan_cleanup(session).materials) == 3


def test_cleanup_deletes_only_old_materials_and_their_mappings(old_db, tmp_path):
    path, engine, sessions = old_db
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    for number in (1, 2, 3):
        (uploads / f"stored{number}.pdf").write_bytes(b"%PDF-1.4 keep me")
    with session_scope(sessions) as session:
        session.add(
            Material(
                title="New",
                material_type="handouts",
                stored_name="n.pdf",
                checksum="new",
                status="indexed",
                book_code="CS101",
            )
        )
        session.flush()
        session.add(
            MaterialGroup(
                material_id=session.query(Material).filter_by(checksum="new").one().id,
                group_id="g1@g.us",
            )
        )
    before = cleanup.table_counts(engine)

    backup = cleanup.backup_sqlite(str(path), str(tmp_path / "backups"))
    with session_scope(sessions) as session:
        result = cleanup.apply_cleanup(session)

    after = cleanup.table_counts(engine)
    assert (result.materials_deleted, result.mapping_rows_deleted) == (3, 6)
    assert after["materials"] == before["materials"] - 3 == 1
    assert after["material_groups"] == before["material_groups"] - 6 == 1
    for table in ("group_settings", "group_warnings", "audit_logs"):
        assert after[table] == before[table], table  # unrelated data untouched
    assert len(list(uploads.iterdir())) == 3  # PDF files stay on disk
    # the backup still holds everything that existed before the cleanup
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 4
        assert db.execute("SELECT COUNT(*) FROM material_groups").fetchone()[0] == 7


def test_cleanup_with_nothing_to_delete_changes_nothing(old_db):
    _, engine, sessions = old_db
    with session_scope(sessions) as session:
        cleanup.apply_cleanup(session)
    before = cleanup.table_counts(engine)
    with session_scope(sessions) as session:
        result = cleanup.apply_cleanup(session)
    assert (result.materials_deleted, result.mapping_rows_deleted) == (0, 0)
    assert cleanup.table_counts(engine) == before


def test_after_cleanup_new_records_work_and_old_categories_are_refused(old_db):
    _, _, sessions = old_db
    with session_scope(sessions) as session:
        cleanup.apply_cleanup(session)
    for old in ("notes", "assignment", "past_paper"):
        with pytest.raises(ValueError):
            Material(
                title="x",
                material_type=old,
                stored_name="s",
                checksum="c",
                status="indexed",
            )
    with session_scope(sessions) as session:
        session.add(
            Material(
                title="New",
                material_type="final_term_files",
                stored_name="n.pdf",
                checksum="n",
                status="indexed",
                book_code="CS101",
            )
        )
    with session_scope(sessions) as session:
        assert session.query(Material).one().book_code == "CS101"


def test_a_backup_never_overwrites_an_existing_one_and_needs_a_database(tmp_path):
    path = tmp_path / "db.sqlite"
    make_old_database(path)
    from datetime import datetime

    moment = datetime(2026, 1, 2, 3, 4, 5)
    first = cleanup.backup_sqlite(str(path), str(tmp_path / "b"), moment)
    assert first.name == "study_mate_before_category_reset_20260102_030405.db"
    with pytest.raises(FileExistsError):
        cleanup.backup_sqlite(str(path), str(tmp_path / "b"), moment)
    with pytest.raises(FileNotFoundError):
        cleanup.backup_sqlite(str(tmp_path / "missing.db"), str(tmp_path / "b"))


def test_only_the_removed_materials_vectors_are_deleted(tmp_path):
    store = VectorStore.in_memory("cleanup_test")
    embedder = HashingEmbedder()
    for material_id, body in (
        (1, "old notes about cells"),
        (99, "new handout about atoms"),
    ):
        pdf = make_pdf(tmp_path / f"{material_id}.pdf", [body])
        chunks = chunk_pages(read_pdf(pdf, 10_000_000, 100).pages)
        store.add(
            material_id,
            f"M{material_id}",
            chunks,
            embedder.embed([c.text for c in chunks]),
        )
    total = store.count()
    assert cleanup.delete_vectors(store, [1]) == []
    assert 0 < store.count() < total  # material 99's vectors are still there
    assert cleanup.delete_vectors(store, [1, 12345]) == []  # missing ids are harmless


def _run_script(db_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_path}"}
    return subprocess.run(
        [sys.executable, "scripts/reset_material_categories.py", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_the_script_defaults_to_a_dry_run_then_applies_with_a_backup(tmp_path):
    path = tmp_path / "study_mate.db"
    make_old_database(path)
    backups = tmp_path / "backups"

    dry = _run_script(path, "--backup-dir", str(backups))
    assert dry.returncode == 0, dry.stderr
    assert (
        "DRY RUN" in dry.stdout and "Old-category materials to delete: 3" in dry.stdout
    )
    assert "material_groups.material_id -> materials.id" in dry.stdout
    assert not backups.exists()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 3

    real = _run_script(path, "--apply", "--skip-vectors", "--backup-dir", str(backups))
    assert real.returncode == 0, real.stderr + real.stdout
    assert (
        "Backup created:" in real.stdout
        and "only materials and material_groups changed" in real.stdout
    )
    assert len(list(backups.glob("study_mate_before_category_reset_*.db"))) == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM group_warnings").fetchone()[0] == 1


def test_the_script_stops_when_there_is_no_database(tmp_path):
    result = _run_script(tmp_path / "nothing.db")
    assert result.returncode == 1 and "No database found" in result.stdout