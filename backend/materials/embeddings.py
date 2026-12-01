import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from backend.config import settings


class Embedder(Protocol):
    """Turns texts into lists of numbers so that similar meanings end up close together."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    """The real embedder: a multilingual model that understands English and Urdu.
    The model (about 0.44 GB) is downloaded the first time it is used."""

    def __init__(self, model_name: str):
        self._model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as err:
                raise RuntimeError(
                    "sentence-transformers is not installed. Run: pip install sentence-transformers"
                ) from err
            self._model = SentenceTransformer(self._model_name)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._load().encode(
            texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False
        )
        return [vector.tolist() for vector in vectors]


class HashingEmbedder:
    """A tiny stand-in for tests: it only matches shared words, it does not
    understand meaning, and it needs no download. Never use it for real notes."""

    def __init__(self, dims: int = 256):
        self._dims = dims

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    def _one(self, text: str) -> list[float]:
        vector = [0.0] * self._dims
        for word in re.findall(r"\w+", text.lower()):
            slot = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16) % self._dims
            vector[slot] += 1.0
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0:
            vector[0], norm = 1.0, 1.0
        return [v / norm for v in vector]


@lru_cache
def get_default_embedder() -> Embedder:
    return SentenceTransformerEmbedder(settings.embedding_model)
