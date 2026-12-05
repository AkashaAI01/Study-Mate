"""Add a PDF to AK's library and give chosen groups access to it.

Run from the project root, for example:
    python scripts/ingest_pdf.py --file notes.pdf --title "CS101 Lecture 1" ^
        --book-code CS101 --type handouts --group 1203...@g.us

--type must be one of: handouts, midterm_files, final_term_files, assignments.

The first run downloads the embedding model (about 0.44 GB).
Use --hash-embedder only to check the pipeline quickly without that download;
it writes to a separate test library and must not be used for real notes.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--subject", default="")
    parser.add_argument(
        "--book-code", default="", help="for example CS101 (what !notes searches by)"
    )
    parser.add_argument(
        "--type",
        default="handouts",
        dest="material_type",
        choices=["handouts", "midterm_files", "final_term_files", "assignments"],
    )
    parser.add_argument(
        "--group", action="append", default=[], help="repeat for several groups"
    )
    parser.add_argument("--uploader", default="owner")
    parser.add_argument("--hash-embedder", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.database import init_db, session_scope
    from backend.materials.embeddings import HashingEmbedder, get_default_embedder
    from backend.materials.retrieval import VectorStore, get_default_store
    from backend.materials.upload import ingest_pdf

    init_db()
    if args.hash_embedder:
        embedder, store = (
            HashingEmbedder(),
            VectorStore.persistent(settings.chroma_path + "_hashtest"),
        )
    else:
        embedder, store = get_default_embedder(), get_default_store()

    with session_scope() as session:
        result = ingest_pdf(
            source=args.file,
            title=args.title,
            subject=args.subject,
            material_type=args.material_type,
            group_ids=args.group,
            uploader=args.uploader,
            session=session,
            store=store,
            embedder=embedder,
            settings=settings,
            book_code=args.book_code,
        )
    print(f"{'OK' if result.ok else 'REJECTED'} [{result.status}] {result.message}")
    if result.material_id:
        print(
            f"material id: {result.material_id}, pages: {result.pages}, pieces: {result.chunks}"
        )
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())