"""Lets !ask answer from the PDFs in Google Drive.

For a book code (for example CS301) we look in the handouts, midterm and final term
folders, read each PDF the first time it is needed, and keep its text pieces in
ChromaDB. After that, questions are answered from those pieces, with the file name
and page as the source. Assignments are not used for answers on purpose, so AK does
not hand out assignment solutions.

A Drive file gets a stable number made from its Drive id and its last-edit time:
if the teacher replaces a file, it is read again as a new file.
"""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.materials.drive import DriveError, DriveFile
from backend.materials.embeddings import Embedder
from backend.materials.pdf_reader import PdfError, chunk_pages, looks_scanned, read_pdf
from backend.materials.retrieval import VectorStore
from backend.services.drive_library import DriveLibrary

logger = logging.getLogger(__name__)

ASK_CATEGORIES = ("handouts", "midterm_files", "final_term_files")


def drive_material_id(file: DriveFile) -> int:
    """A stable whole number for this version of this Drive file. It is always far
    larger than the small numbers used for materials in the database."""
    digest = hashlib.sha1(f"{file.id}|{file.modified or ''}".encode()).digest()
    return (1 << 50) | int.from_bytes(digest[:6], "big")


@dataclass(frozen=True)
class DriveDoc:
    file: DriveFile
    category: str
    material_id: int

    @property
    def title(self) -> str:
        name = self.file.name
        return name[:-4] if name.lower().endswith(".pdf") else name


@dataclass
class IndexReport:
    indexed: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)  # (file name, reason)
    remaining: int = 0  # not started because the time budget ran out


class DriveKnowledge:
    def __init__(
        self,
        library: DriveLibrary,
        store: VectorStore,
        embedder: Embedder,
        max_bytes: int,
        max_pages: int,
        budget_seconds: float = 150,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._library = library
        self._store = store
        self._embedder = embedder
        self._max_bytes = max_bytes
        self._max_pages = max_pages
        self._budget = budget_seconds
        self._clock = clock
        self._indexed: set[int] = set()
        self._unreadable: dict[int, str] = {}  # ids that have no usable text (until restart)
        self._locks: dict[int, threading.Lock] = {}
        self._lock = threading.Lock()

    def documents(self, book_code: str) -> list[DriveDoc]:
        """The PDFs of this book in the folders we answer from. May raise DriveError."""
        docs: dict[str, DriveDoc] = {}
        for category in ASK_CATEGORIES:
            for file in self._library.find(category, book_code, pdf_only=True):
                docs.setdefault(file.id, DriveDoc(file, category, drive_material_id(file)))
        return sorted(docs.values(), key=lambda d: d.file.name.lower())

    def _is_indexed(self, doc: DriveDoc) -> bool:
        if doc.material_id in self._indexed:
            return True
        if self._store.has_material(doc.material_id):
            self._indexed.add(doc.material_id)
            return True
        return False

    def pending(self, docs: list[DriveDoc]) -> list[DriveDoc]:
        """Documents that still have to be read (not stored yet, not known to be unreadable)."""
        return [
            d for d in docs if d.material_id not in self._unreadable and not self._is_indexed(d)
        ]

    def searchable_ids(self, docs: list[DriveDoc]) -> list[int]:
        return [d.material_id for d in docs if self._is_indexed(d)]

    def index(self, docs: list[DriveDoc]) -> IndexReport:
        """Read and store these documents. One bad file never stops the others."""
        report = IndexReport()
        started = self._clock()
        for position, doc in enumerate(docs):
            if self._clock() - started > self._budget:
                report.remaining = len(docs) - position
                break
            try:
                self._index_one(doc)
                report.indexed += 1
            except (DriveError, PdfError, ValueError) as err:
                report.failed.append((doc.file.name, str(err)))
            except Exception as err:  # keep going; the details are in the log
                logger.exception("could not read a Drive file")
                report.failed.append((doc.file.name, type(err).__name__))
        return report

    def _index_one(self, doc: DriveDoc) -> None:
        with self._lock:
            guard = self._locks.setdefault(doc.material_id, threading.Lock())
        with guard:  # two people asking at once read the file once
            if self._is_indexed(doc):
                return
            stored_name = self._library.local_copy(doc.file)
            path = self._library.path_of(stored_name)
            content = read_pdf(path, self._max_bytes, self._max_pages)
            if looks_scanned(content):
                self._unreadable[doc.material_id] = "no readable text (scanned?)"
                raise ValueError("no readable text (scanned?)")
            chunks = chunk_pages(content.pages)
            if not chunks:
                self._unreadable[doc.material_id] = "no readable text"
                raise ValueError("no readable text")
            vectors = self._embedder.embed([c.text for c in chunks])
            try:
                self._store.add(doc.material_id, doc.title, chunks, vectors)
            except Exception:
                self._store.delete_material(doc.material_id)  # never keep half a file
                raise
            self._indexed.add(doc.material_id)