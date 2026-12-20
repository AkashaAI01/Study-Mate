"""Study materials straight from Google Drive.

When someone asks for a book code, we look in the right Drive folder, keep a local
copy in storage/uploads (the only place the WhatsApp adapter may send files from),
and send it. There is no per-group "add" step: anything in the Drive folders can be
requested in any group where AK is switched ON.
"""

import hashlib
import threading
import time
from collections.abc import Callable
from pathlib import Path

from backend.materials.categories import file_matches_book_code
from backend.materials.drive import DriveClient, DriveError, DriveFile, file_extension


def collect_files(
    results: list[tuple[str, list[DriveFile]]],
) -> tuple[list[DriveFile], list[str], list[str]]:
    """Join the files found for several book codes into one list to send.

    `results` is [(book code, its files)] in the order the codes were asked for.
    Returns (the files in that order, the book code each one is listed under, the codes
    that have no files at all). A file that belongs to two requested books is sent once,
    under the first."""
    files: list[DriveFile] = []
    owners: list[str] = []
    missing: list[str] = []
    seen: set[str] = set()
    for code, found in results:
        if not found:
            missing.append(code)
        for file in found:
            if file.id not in seen:
                seen.add(file.id)
                files.append(file)
                owners.append(code)
    return files, owners, missing


def _belongs_to(file: DriveFile, book_code: str) -> bool:
    """The code starts the file's name, or the name of a folder the file is in."""
    return file_matches_book_code(file.name, book_code) or any(
        file_matches_book_code(folder, book_code) for folder in file.folders
    )


class DriveLibrary:
    def __init__(
        self,
        client: DriveClient,
        uploads_dir: Path,
        max_bytes: int,
        cache_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._uploads = Path(uploads_dir)
        self._max_bytes = max_bytes
        self._cache_seconds = cache_seconds
        self._clock = clock
        self._listings: dict[str, tuple[float, list[DriveFile]]] = {}
        self._download_locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def find(
        self, category: str, book_code: str, pdf_only: bool = False
    ) -> list[DriveFile]:
        """Files of this category for this book code, by name, at any depth of the category's
        folder tree: any format (PDF, Word, text, code, ...), or only the PDFs with `pdf_only`
        (what !ask can read). A file belongs to the book if its own name starts with the code
        (CS301 - Lecture 1.pdf) or it sits in a folder whose name does (CS301/Midterm 2024.pdf).
        The listing is remembered for a minute, so busy groups do not hammer Drive."""
        now = self._clock()
        with self._lock:
            cached = self._listings.get(category)
        if cached and now - cached[0] < self._cache_seconds:
            files = cached[1]
        else:
            files = self._client.list_files(category)  # may raise DriveError
            with self._lock:
                self._listings[category] = (now, files)
        return sorted(
            (
                f
                for f in files
                if _belongs_to(f, book_code) and (f.is_pdf or not pdf_only)
            ),
            key=lambda f: (f.name.lower(), f.folders),
        )

    def path_of(self, stored_name: str) -> Path:
        """Where a stored copy lives on disk."""
        return self._uploads / stored_name

    def local_copy(self, file: DriveFile) -> str:
        """Make sure this file is in storage/uploads and return its stored name.
        A file that was replaced in Drive gets a new copy (the name includes its edit time)."""
        stamp = file.modified or str(file.size or "")
        digest = hashlib.sha1(stamp.encode()).hexdigest()[:8]
        stored_name = f"drive_{file.id}_{digest}{file_extension(file.name)}"
        target = self._uploads / stored_name
        with self._lock:
            guard = self._download_locks.setdefault(stored_name, threading.Lock())
        with guard:  # two people asking for the same file at once download it once
            if not (target.is_file() and target.stat().st_size > 0):
                self._client.download(file, target, self._max_bytes)
        return stored_name


__all__ = ["DriveError", "DriveLibrary"]