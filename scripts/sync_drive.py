"""Import PDFs from your Google Drive study-material folders into AK's library.

Run from the project root.

1) Check the configuration and connection (changes nothing):
       python scripts/sync_drive.py --check

2) See what would be imported (downloads nothing):
       python scripts/sync_drive.py --group 1203...@g.us --dry-run

3) Import. Only the groups you list can receive these files:
       python scripts/sync_drive.py --group 1203...@g.us --group 1204...@g.us

PDF file names must start with the book code: "CS101 - Lecture 1.pdf".
The first real run downloads the embedding model (about 0.44 GB).
Use --hash-embedder only to test the pipeline; it writes to a separate test library.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="only test config + connection"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--group", action="append", default=[], help="repeat for several groups"
    )
    parser.add_argument(
        "--category",
        action="append",
        choices=["handouts", "midterm_files", "final_term_files", "assignments"],
        help="limit to some categories (default: all four)",
    )
    parser.add_argument("--uploader", default="drive-sync")
    parser.add_argument("--hash-embedder", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.materials.drive import DriveClient, DriveError, config_problems

    problems = config_problems(settings)
    if problems:
        print("Google Drive is not fully configured yet:")
        for problem in problems:
            print(f"  - {problem}")
        print("See the setup steps in README.md (section: Google Drive).")
        return 1
    try:
        client = DriveClient.from_settings(settings)
    except DriveError as err:
        print(f"Drive error: {err}")
        return 1

    if args.check:
        try:
            names = client.check_folders()
        except DriveError as err:
            print(f"Drive error: {err}")
            return 1
        print("Connected. Folders found:")
        for category, name in names.items():
            print(f"  {category}: '{name}'")
        return 0

    if not args.group:
        print("Give at least one --group: a material nobody can see is useless.")
        return 1

    from backend.database import SessionLocal, init_db
    from backend.materials.categories import MATERIAL_TYPES
    from backend.materials.embeddings import HashingEmbedder, get_default_embedder
    from backend.materials.retrieval import VectorStore, get_default_store
    from backend.services.drive_sync import sync_drive

    init_db()
    if args.hash_embedder:
        embedder, store = (
            HashingEmbedder(),
            VectorStore.persistent(settings.chroma_path + "_hashtest"),
        )
    else:
        embedder, store = get_default_embedder(), get_default_store()

    report = sync_drive(
        client=client,
        categories=args.category or sorted(MATERIAL_TYPES),
        group_ids=args.group,
        session_factory=SessionLocal,
        store=store,
        embedder=embedder,
        settings=settings,
        uploader=args.uploader,
        dry_run=args.dry_run,
        on_progress=print,
    )
    print(f"\nImported: {len(report.imported)}")
    for line in report.imported:
        print(f"  + {line}")
    print(f"Already in library (access updated): {len(report.duplicates)}")
    print(f"Skipped: {len(report.skipped)}")
    for name, reason in report.skipped:
        print(f"  - {name}: {reason}")
    print(f"Failed: {len(report.failed)}")
    for name, reason in report.failed:
        print(f"  ! {name}: {reason}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())