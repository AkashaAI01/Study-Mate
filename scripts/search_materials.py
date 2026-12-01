"""Ask a group's library a question and see which pieces come back.

    python scripts/search_materials.py --group 1203...@g.us --query "what is photosynthesis"

A group only ever finds materials that were given to that group.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--group", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("-k", type=int, default=4)
    parser.add_argument("--hash-embedder", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.database import init_db, session_scope
    from backend.materials.embeddings import HashingEmbedder, get_default_embedder
    from backend.materials.retrieval import VectorStore, get_default_store, retrieve

    init_db()
    if args.hash_embedder:
        embedder, store = (
            HashingEmbedder(),
            VectorStore.persistent(settings.chroma_path + "_hashtest"),
        )
    else:
        embedder, store = get_default_embedder(), get_default_store()

    with session_scope() as session:
        hits = retrieve(session, store, embedder, args.group, args.query, args.k)
    if not hits:
        print("Nothing found for this group.")
        return 1
    for hit in hits:
        print(f"[{hit.score:.2f}] {hit.title}, page {hit.page}: {hit.text[:140]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
