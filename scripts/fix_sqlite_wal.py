"""One-time repair: turn a SQLite database that was last used in WAL mode into a normal
(DELETE mode) database, so it opens on an Azure Files share.

Why: a database file remembers that it is in WAL mode. On Azure Files that mode cannot
work, and AK then stops at start with "sqlite3.OperationalError: locking protocol".

Run it on your own computer, on COPIES of the files you downloaded from the file share:

    python scripts/fix_sqlite_wal.py  C:/backup/study_mate.db  C:/backup/study_mate.fixed.db

The folder of the first file may also hold study_mate.db-wal and study_mate.db-shm; they
are used (so no recent data is lost). Nothing is changed in the original files.
"""

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path


def repair(source: Path, target: Path) -> int:
    """Write a clean DELETE-mode copy of `source` to `target`; returns the table count."""
    if not source.is_file():
        raise SystemExit(f"not found: {source}")
    with tempfile.TemporaryDirectory() as work:
        local = Path(work) / source.name
        for suffix in ("", "-wal", "-shm"):
            part = Path(str(source) + suffix)
            if part.is_file():
                shutil.copy2(part, Path(str(local) + suffix))
        db = sqlite3.connect(local)
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # move the WAL data into the file
            mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            if mode.lower() != "delete":
                raise SystemExit(f"could not switch to DELETE mode (still {mode})")
            problems = db.execute("PRAGMA integrity_check").fetchall()
            if problems != [("ok",)]:
                raise SystemExit(f"integrity check failed: {problems[:3]}")
            tables = db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
        finally:
            db.close()
        for suffix in ("-wal", "-shm"):
            Path(str(local) + suffix).unlink(missing_ok=True)
        shutil.copy2(local, target)
    return tables


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    count = repair(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"OK: {sys.argv[2]} is in DELETE mode ({count} tables, integrity ok).")