from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

import chromadb
from chromadb.config import Settings as ChromaSettings
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.materials.embeddings import Embedder
from backend.materials.pdf_reader import Chunk
from backend.models.material import Material, MaterialGroup

COLLECTION = "study_materials"
BATCH = 500


@dataclass(frozen=True)
class Hit:
    material_id: int
    title: str
    page: int
    text: str
    score: float  # 1.0 = identical meaning; lower = less similar


class VectorStore:
    """A thin wrapper around ChromaDB so the rest of AK never touches it directly."""

    def __init__(self, collection):
        self._collection = collection

    @classmethod
    def persistent(cls, path: str) -> "VectorStore":
        client = chromadb.PersistentClient(
            path=path, settings=ChromaSettings(anonymized_telemetry=False)
        )
        return cls(
            client.get_or_create_collection(
                COLLECTION, metadata={"hnsw:space": "cosine"}
            )
        )

    @classmethod
    def in_memory(cls, name: str = COLLECTION) -> "VectorStore":
        client = chromadb.EphemeralClient(ChromaSettings(anonymized_telemetry=False))
        return cls(
            client.get_or_create_collection(name, metadata={"hnsw:space": "cosine"})
        )

    def count(self) -> int:
        return self._collection.count()

    def add(
        self,
        material_id: int,
        title: str,
        chunks: list[Chunk],
        vectors: list[list[float]],
    ) -> None:
        for start in range(0, len(chunks), BATCH):
            part = chunks[start : start + BATCH]
            self._collection.add(
                ids=[f"{material_id}:{c.index}" for c in part],
                embeddings=vectors[start : start + BATCH],
                documents=[c.text for c in part],
                metadatas=[
                    {"material_id": material_id, "title": title, "page": c.page}
                    for c in part
                ],
            )

    def has_material(self, material_id: int) -> bool:
        """True if at least one piece of this material is stored."""
        found = self._collection.get(
            where={"material_id": material_id}, limit=1, include=[]
        )
        return bool(found["ids"])

    def delete_material(self, material_id: int) -> None:
        self._collection.delete(where={"material_id": material_id})

    def query(
        self, vector: list[float], material_ids: Iterable[int], k: int
    ) -> list[Hit]:
        ids = list(material_ids)
        if not ids:
            return []
        found = self._collection.query(
            query_embeddings=[vector],
            n_results=k,
            where={"material_id": {"$in": ids}},
            include=["documents", "metadatas", "distances"],
        )
        hits = []
        for text, meta, distance in zip(
            found["documents"][0],
            found["metadatas"][0],
            found["distances"][0],
            strict=True,
        ):
            hits.append(
                Hit(
                    material_id=int(meta["material_id"]),
                    title=str(meta["title"]),
                    page=int(meta["page"]),
                    text=text,
                    score=round(1.0 - float(distance), 4),
                )
            )
        return hits


@lru_cache
def get_default_store() -> VectorStore:
    return VectorStore.persistent(settings.chroma_path)


def allowed_material_ids(session: Session, group_id: str) -> list[int]:
    """The ONLY materials this group may see: searchable ones mapped to it in the database.
    The database, not ChromaDB, is the source of truth for access."""
    query = (
        select(MaterialGroup.material_id)
        .join(Material, Material.id == MaterialGroup.material_id)
        .where(MaterialGroup.group_id == group_id, Material.status == "indexed")
    )
    return list(session.scalars(query))


def retrieve(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    group_id: str,
    question: str,
    k: int = 4,
) -> list[Hit]:
    """Find the pieces of this group's materials that best match the question."""
    ids = allowed_material_ids(session, group_id)
    if not ids or not question.strip():
        return []
    vector = embedder.embed([question])[0]
    return store.query(vector, ids, k)