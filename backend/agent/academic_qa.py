import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from backend.agent.llm import LLM, LLMError
from backend.agent.prompts import qa_messages
from backend.materials.embeddings import Embedder
from backend.materials.retrieval import Hit, VectorStore, retrieve

MAX_ANSWER_CHARS = 1500


@dataclass(frozen=True)
class Source:
    number: int
    title: str
    page: int


@dataclass(frozen=True)
class QAResult:
    status: str  # answered | not_found | error
    text: str = ""
    sources: tuple[Source, ...] = ()


class QAService:
    """Answers questions ONLY from a group's approved notes, and shows where the answer came from."""

    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        llm: LLM,
        agent_name: str,
        min_score: float,
        top_k: int,
    ):
        self._store = store
        self._embedder = embedder
        self._llm = llm
        self._name = agent_name
        self._min_score = min_score
        self._top_k = top_k

    def retrieve(self, session: Session, group_id: str, question: str) -> list[Hit]:
        """The pieces of this group's notes that are close enough to the question to be worth reading."""
        hits = retrieve(
            session, self._store, self._embedder, group_id, question, self._top_k
        )
        return [hit for hit in hits if hit.score >= self._min_score]

    def retrieve_from(self, material_ids: list[int], question: str) -> list[Hit]:
        """Like retrieve(), but searching exactly these materials (no database lookup).
        Used for Google Drive books. The same page appearing in two Drive folders is
        returned only once."""
        if not material_ids or not question.strip():
            return []
        vector = self._embedder.embed([question])[0]
        hits = self._store.query(vector, material_ids, self._top_k * 2)
        seen: set[str] = set()
        unique = []
        for hit in hits:
            key = " ".join(hit.text.split()).lower()
            if hit.score < self._min_score or key in seen:
                continue
            seen.add(key)
            unique.append(hit)
        return unique[: self._top_k]

    def answer(self, question: str, hits: list[Hit]) -> QAResult:
        if not hits:
            return QAResult("not_found")
        try:
            result = self._llm.complete(qa_messages(self._name, question, hits))
        except LLMError:
            return QAResult("error")

        text = result.text.strip()
        if text.upper().startswith("NOT_FOUND"):
            return QAResult("not_found")
        cited = sorted(
            {
                int(n)
                for n in re.findall(r"\[(\d{1,2})\]", text)
                if 1 <= int(n) <= len(hits)
            }
        )
        if not cited:
            # No source named means the answer cannot be checked, so it is not shown.
            return QAResult("not_found")
        if len(text) > MAX_ANSWER_CHARS:
            text = text[:MAX_ANSWER_CHARS].rsplit(" ", 1)[0] + " …"
        sources = tuple(Source(n, hits[n - 1].title, hits[n - 1].page) for n in cited)
        return QAResult("answered", text, sources)