"""Copy PDFs from the four Google Drive folders into AK's own library.

Why a copy and not a live lookup? Group access must stay in SQLite (the source of
truth) and the WhatsApp adapter can only send files from storage/uploads. So each
Drive PDF goes through the SAME ingest_pdf() as any other upload: it is validated,
stored, indexed for !ask, tagged with its category and book code, and mapped ONLY to
the groups given. A group that is not mapped can never receive the file.

The book code is read from the start of the file name ('CS101 - Lecture 1.pdf' -> CS101).
"""

import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.config import Settings
from backend.database import session_scope
from backend.materials.categories import (
    MATERIAL_TYPES,
    book_code_from_filename,
    title_from_filename,
)
from backend.materials.drive import DriveClient, DriveError, DriveFile
from backend.materials.embeddings import Embedder
from backend.materials.retrieval import VectorStore
from backend.materials.upload import ingest_pdf
from backend.models.material import Material


@dataclass
class SyncReport:
    imported: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (file, reason)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (file, reason)


def _local_name(name: str) -> str:
    cleaned = re.sub(r"[^\w .-]", "_", Path(name).name, flags=re.UNICODE)[:150]
    return cleaned if cleaned.lower().endswith(".pdf") else f"{cleaned}.pdf"


def _already_imported(session: Session, drive_file_id: str) -> bool:
    return (
        session.scalar(
            select(Material.id).where(Material.drive_file_id == drive_file_id)
        )
        is not None
    )


def sync_drive(
    *,
    client: DriveClient,
    categories: list[str],
    group_ids: list[str],
    session_factory: sessionmaker,
    store: VectorStore,
    embedder: Embedder,
    settings: Settings,
    uploader: str = "drive-sync",
    dry_run: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> SyncReport:
    """Import every new PDF of the chosen categories. Safe to run again: files that
    were already imported are skipped."""
    report = SyncReport()
    say = on_progress or (lambda _line: None)
    max_bytes = settings.max_pdf_mb * 1024 * 1024
    unknown = set(categories) - MATERIAL_TYPES
    if unknown:
        raise ValueError(f"Unknown categories: {sorted(unknown)}")

    with tempfile.TemporaryDirectory(prefix="studymate_drive_") as workdir:
        for category in categories:
            try:
                files = client.list_pdfs(category)
            except DriveError as err:
                report.failed.append((f"[{category}]", str(err)))
                continue
            say(f"{category}: {len(files)} PDF(s) found in Drive")
            for file in files:
                _import_one(
                    file,
                    category,
                    client,
                    group_ids,
                    session_factory,
                    store,
                    embedder,
                    settings,
                    uploader,
                    dry_run,
                    Path(workdir),
                    max_bytes,
                    report,
                )
    return report


def _import_one(
    file: DriveFile,
    category: str,
    client: DriveClient,
    group_ids: list[str],
    session_factory: sessionmaker,
    store: VectorStore,
    embedder: Embedder,
    settings: Settings,
    uploader: str,
    dry_run: bool,
    workdir: Path,
    max_bytes: int,
    report: SyncReport,
) -> None:
    book_code = book_code_from_filename(file.name)
    if book_code is None:
        report.skipped.append((file.name, "no book code at the start of the file name"))
        return
    with session_scope(session_factory) as session:
        if _already_imported(session, file.id):
            report.skipped.append((file.name, "already imported"))
            return
    if dry_run:
        report.imported.append(f"{file.name} (would import as {category}, {book_code})")
        return
    try:
        local = client.download(file, workdir / _local_name(file.name), max_bytes)
        with session_scope(session_factory) as session:
            result = ingest_pdf(
                source=local,
                title=title_from_filename(file.name, book_code),
                subject=book_code,
                material_type=category,
                group_ids=group_ids,
                uploader=uploader,
                session=session,
                store=store,
                embedder=embedder,
                settings=settings,
                book_code=book_code,
                drive_file_id=file.id,
            )
    except DriveError as err:
        report.failed.append((file.name, str(err)))
        return
    except Exception as err:  # one bad file must not stop the whole sync
        report.failed.append((file.name, f"unexpected error ({type(err).__name__})"))
        return
    finally:
        (workdir / _local_name(file.name)).unlink(missing_ok=True)
    if not result.ok:
        report.failed.append((file.name, result.message))
    elif result.status == "duplicate":
        report.duplicates.append(file.name)
    else:
        report.imported.append(f"{file.name} ({category}, {book_code})")