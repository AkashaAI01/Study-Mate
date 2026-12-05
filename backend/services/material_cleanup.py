"""Safe, targeted removal of material records that use the OLD categories
(notes, assignment, past_paper).

What it removes:   rows in `materials` whose material_type is not one of the four new
                   categories, and the matching rows in `material_groups`.
What it NEVER does: touch other tables, delete PDF files on disk, delete anything in
                   Google Drive, or wipe the database or the whole ChromaDB library.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, delete, func, inspect, select, text
from sqlalchemy.orm import Session

from backend.materials.categories import MATERIAL_TYPES
from backend.materials.retrieval import VectorStore
from backend.models.material import Material, MaterialGroup

CHUNK = 500  # SQLite limits how many values one query may carry


@dataclass(frozen=True)
class OldMaterial:
    id: int
    title: str
    material_type: str
    stored_name: str


@dataclass
class CleanupPlan:
    materials: list[OldMaterial] = field(default_factory=list)
    mapping_rows: int = 0

    @property
    def ids(self) -> list[int]:
        return [m.id for m in self.materials]


@dataclass
class CleanupResult:
    materials_deleted: int
    mapping_rows_deleted: int


def plan_cleanup(session: Session) -> CleanupPlan:
    """Look only: which records WOULD be removed."""
    rows = session.execute(
        select(
            Material.id, Material.title, Material.material_type, Material.stored_name
        )
        .where(Material.material_type.not_in(MATERIAL_TYPES))
        .order_by(Material.id)
    ).all()
    plan = CleanupPlan([OldMaterial(*row) for row in rows])
    for start in range(0, len(plan.ids), CHUNK):
        plan.mapping_rows += (
            session.scalar(
                select(func.count())
                .select_from(MaterialGroup)
                .where(MaterialGroup.material_id.in_(plan.ids[start : start + CHUNK]))
            )
            or 0
        )
    return plan


def apply_cleanup(session: Session) -> CleanupResult:
    """Delete the planned rows (mappings first, because of the foreign key).
    The caller commits. Nothing outside these two tables is touched."""
    plan = plan_cleanup(session)
    mappings = materials = 0
    for start in range(0, len(plan.ids), CHUNK):
        ids = plan.ids[start : start + CHUNK]
        mappings += session.execute(
            delete(MaterialGroup).where(MaterialGroup.material_id.in_(ids))
        ).rowcount
        materials += session.execute(
            delete(Material).where(Material.id.in_(ids))
        ).rowcount
    return CleanupResult(materials, mappings)


def delete_vectors(store: VectorStore, material_ids: Sequence[int]) -> list[int]:
    """Remove ONLY these materials' vectors from ChromaDB (so a reused id can never
    collide with an old vector). Returns the ids that failed."""
    failed = []
    for material_id in material_ids:
        try:
            store.delete_material(material_id)
        except Exception:  # report it, keep going
            failed.append(material_id)
    return failed


def backup_sqlite(
    database_path: str, backup_dir: str, now: datetime | None = None
) -> Path:
    """A consistent copy of the whole SQLite file, made with SQLite's own backup API."""
    source = Path(database_path)
    if not source.is_file():
        raise FileNotFoundError(f"Database file not found: {source}")
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    target_dir = Path(backup_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"study_mate_before_category_reset_{stamp}.db"
    if target.exists():
        raise FileExistsError(f"Backup already exists: {target}")
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    return target


def table_counts(engine: Engine) -> dict[str, int]:
    """Row count of every table (used to prove unrelated data was not touched)."""
    counts = {}
    with engine.connect() as connection:
        for name in sorted(inspect(engine).get_table_names()):
            counts[name] = connection.execute(
                text(f'SELECT COUNT(*) FROM "{name}"')
            ).scalar_one()
    return counts


def foreign_keys(engine: Engine) -> list[str]:
    """Every foreign key in the database, as readable text."""
    inspector = inspect(engine)
    found = []
    for table in sorted(inspector.get_table_names()):
        for fk in inspector.get_foreign_keys(table):
            found.append(
                f"{table}.{','.join(fk['constrained_columns'])} -> "
                f"{fk['referred_table']}.{','.join(fk['referred_columns'])}"
            )
    return found