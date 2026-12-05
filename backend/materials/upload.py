import hashlib
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.materials.categories import MATERIAL_TYPES, normalize_book_code
from backend.materials.embeddings import Embedder
from backend.materials.pdf_reader import PdfError, chunk_pages, looks_scanned, read_pdf
from backend.materials.retrieval import VectorStore
from backend.models.material import Material, MaterialGroup

MAX_TITLE_CHARS = 120


@dataclass(frozen=True)
class IngestResult:
    ok: bool
    status: str  # indexed | needs_ocr | duplicate | rejected
    message: str
    material_id: int | None = None
    pages: int = 0
    chunks: int = 0


def _rejected(message: str) -> IngestResult:
    return IngestResult(False, "rejected", message)


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def map_to_groups(session: Session, material_id: int, group_ids: list[str]) -> None:
    """Let these groups see the material. Safe to repeat."""
    existing = set(
        session.scalars(
            select(MaterialGroup.group_id).where(
                MaterialGroup.material_id == material_id
            )
        )
    )
    for group_id in group_ids:
        if group_id not in existing:
            session.add(MaterialGroup(material_id=material_id, group_id=group_id))


def ingest_pdf(
    *,
    source: Path,
    title: str,
    subject: str,
    material_type: str,
    group_ids: list[str],
    uploader: str,
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    settings: Settings,
    book_code: str = "",
    drive_file_id: str = "",
) -> IngestResult:
    """Validate a PDF, store it safely, index it, and give the chosen groups access.

    `book_code` (for example CS101) is what !notes, !handouts and the other material
    commands search by. `drive_file_id` is set only for files imported from Google Drive."""
    title = title.strip()
    if not title or len(title) > MAX_TITLE_CHARS:
        return _rejected(f"The title must be 1 to {MAX_TITLE_CHARS} characters.")
    if material_type not in MATERIAL_TYPES:
        return _rejected(
            f"The type must be one of: {', '.join(sorted(MATERIAL_TYPES))}."
        )
    code = ""
    if book_code.strip():
        code = normalize_book_code(book_code) or ""
        if not code:
            return _rejected(
                "The book code must be 2 to 20 letters, digits, '-' or '_' (for example CS101)."
            )
    groups = sorted({g.strip() for g in group_ids if g.strip()})
    if not groups:
        return _rejected(
            "Choose at least one group; a material nobody can see is useless."
        )
    if not source.is_file():
        return _rejected("The file was not found.")

    try:
        content = read_pdf(
            source, settings.max_pdf_mb * 1024 * 1024, settings.max_pdf_pages
        )
    except PdfError as err:
        return _rejected(str(err))

    checksum = _checksum(source)
    existing = session.scalar(select(Material).where(Material.checksum == checksum))
    if existing:
        if code and not existing.book_code:
            existing.book_code = code
        if drive_file_id and not existing.drive_file_id:
            existing.drive_file_id = drive_file_id
        map_to_groups(session, existing.id, groups)
        return IngestResult(
            True,
            "duplicate",
            f"This file is already stored as material #{existing.id}; it is now available to the chosen groups.",
            existing.id,
            existing.pages,
            existing.chunk_count,
        )

    chunks = [] if looks_scanned(content) else chunk_pages(content.pages)
    status = "indexed" if chunks else "needs_ocr"

    uploads = Path(settings.uploads_dir)
    uploads.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.pdf"  # our own name: the uploader's file name is never used as a path
    stored_path = uploads / stored_name
    shutil.copy2(source, stored_path)

    material = Material(
        title=title,
        subject=subject.strip(),
        material_type=material_type,
        book_code=code,
        drive_file_id=drive_file_id,
        original_name=source.name[:200],
        stored_name=stored_name,
        checksum=checksum,
        pages=content.page_count,
        chunk_count=len(chunks),
        status=status,
        uploader=uploader,
    )
    session.add(material)
    session.flush()  # gives the material its id

    try:
        if chunks:
            vectors = embedder.embed([c.text for c in chunks])
            store.add(material.id, title, chunks, vectors)
        map_to_groups(session, material.id, groups)
    except Exception:
        # Leave nothing half-finished behind: no file, no vectors, no database row.
        stored_path.unlink(missing_ok=True)
        store.delete_material(material.id)
        session.rollback()
        raise

    if status == "needs_ocr":
        message = "Stored, but the PDF has almost no text (a scan?), so it cannot be searched yet. OCR comes in a later version."
    else:
        message = f"Indexed {len(chunks)} pieces from {content.page_count} pages."
    return IngestResult(
        True, status, message, material.id, content.page_count, len(chunks)
    )