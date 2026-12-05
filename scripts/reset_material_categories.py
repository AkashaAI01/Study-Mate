"""One-time cleanup: remove material records that use the OLD categories
(notes, assignment, past_paper) so the library starts fresh with the four new ones.

Run from the project root. The default is a DRY RUN that only reports:
    python scripts/reset_material_categories.py

To really delete (a backup of the database is made FIRST):
    python scripts/reset_material_categories.py --apply

What is deleted:  old rows in `materials` + their rows in `material_groups`,
                  + their vectors in ChromaDB (only those materials).
What is kept:     every other table and row, the PDF files in storage/uploads,
                  everything in Google Drive, and the rest of ChromaDB.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--apply", action="store_true", help="really delete (default: dry run)"
    )
    parser.add_argument(
        "--skip-vectors", action="store_true", help="do not touch ChromaDB"
    )
    parser.add_argument("--backup-dir", default="storage/backups")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.database import engine, init_db, session_scope
    from backend.services import material_cleanup as cleanup

    if engine.url.get_backend_name() != "sqlite" or not engine.url.database:
        print("This script only supports a SQLite file database.")
        return 1
    db_path = engine.url.database
    if not Path(db_path).is_file():
        print(f"No database found at {db_path}. Nothing to clean.")
        return 1

    init_db()  # adds the new columns if this is an older database
    print(f"Database: {db_path}")
    print("\nTables and row counts (before):")
    before = cleanup.table_counts(engine)
    for name, count in before.items():
        print(f"  {name}: {count}")
    print("\nForeign keys:")
    for line in cleanup.foreign_keys(engine) or ["  (none)"]:
        print(f"  {line}")

    with session_scope() as session:
        plan = cleanup.plan_cleanup(session)
    print(f"\nOld-category materials to delete: {len(plan.materials)}")
    for m in plan.materials:
        print(f"  #{m.id} [{m.material_type}] {m.title}  (file kept: {m.stored_name})")
    print(f"material_groups rows to delete: {plan.mapping_rows}")

    if not args.apply:
        print("\nDRY RUN: nothing was changed. Add --apply to delete.")
        return 0
    if not plan.materials:
        print("\nNothing to delete.")
        return 0

    backup = cleanup.backup_sqlite(db_path, args.backup_dir)
    print(f"\nBackup created: {backup}")
    with session_scope() as session:
        result = cleanup.apply_cleanup(session)
    print(
        f"Deleted {result.materials_deleted} materials and "
        f"{result.mapping_rows_deleted} material_groups rows."
    )

    if not args.skip_vectors:
        from backend.materials.retrieval import get_default_store

        failed = cleanup.delete_vectors(get_default_store(), plan.ids)
        print(
            "Vectors removed from ChromaDB."
            if not failed
            else f"Could not remove vectors for materials: {failed}"
        )

    after = cleanup.table_counts(engine)
    print("\nTables and row counts (after):")
    for name, count in after.items():
        print(f"  {name}: {count}")
    changed = {n for n in after if after[n] != before.get(n)}
    unexpected = changed - {"materials", "material_groups"}
    print(
        "\nOK: only materials and material_groups changed."
        if not unexpected
        else f"WARNING: unexpected tables changed: {sorted(unexpected)}"
    )
    print(f"PDF files in {settings.uploads_dir} were NOT deleted.")
    return 0 if not unexpected else 1


if __name__ == "__main__":
    raise SystemExit(main())