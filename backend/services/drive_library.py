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
from backend.materials.drive import DriveClient, DriveError, DriveFile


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

    def find(self, category: str, book_code: str) -> list[DriveFile]:
        """PDFs of this category whose file name starts with the book code, by name.
        The folder listing is remembered for a minute, so busy groups do not hammer Drive."""
        now = self._clock()
        with self._lock:
            cached = self._listings.get(category)
        if cached and now - cached[0] < self._cache_seconds:
            files = cached[1]
        else:
            files = self._client.list_pdfs(category)  # may raise DriveError
            with self._lock:
                self._listings[category] = (now, files)
        return sorted(
            (f for f in files if file_matches_book_code(f.name, book_code)),
            key=lambda f: f.name.lower(),
        )

    def path_of(self, stored_name: str) -> Path:
        """Where a stored copy lives on disk."""
        return self._uploads / stored_name

    def local_copy(self, file: DriveFile) -> str:
        """Make sure this file is in storage/uploads and return its stored name.
        A file that was replaced in Drive gets a new copy (the name includes its edit time)."""
        stamp = file.modified or str(file.size or "")
        digest = hashlib.sha1(stamp.encode()).hexdigest()[:8]
        stored_name = f"drive_{file.id}_{digest}.pdf"
        target = self._uploads / stored_name
        with self._lock:
            guard = self._download_locks.setdefault(stored_name, threading.Lock())
        with guard:  # two people asking for the same file at once download it once
            if not (target.is_file() and target.stat().st_size > 0):
                self._client.download(file, target, self._max_bytes)
        return stored_name


__all__ = ["DriveError", "DriveLibrary"]