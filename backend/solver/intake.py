"""Turn an upload (one file or a ZIP) into the question file plus its supporting files.

ZIP members are only ever read into memory: nothing is extracted to disk or executed."""

import hashlib
import io
import re
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from backend.solver.reader import CODE_EXTENSIONS, TEXT_EXTENSIONS, ReadError, read_text

MAX_FILES = 60
MAX_TOTAL_BYTES = 40 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_RATIO = 100
READABLE = {"pdf", "docx"} | TEXT_EXTENSIONS
QUESTION_TYPES = {"pdf", "docx", "txt", "md"}
SIGNALS = (r"\bassignment\b|\bgdb\b", r"\bmarks\b", r"\bquestion|\btask\b|\bQ\.?\s*\d",
           r"\bsubmi|\bupload", r"due date|deadline|last date")


@dataclass
class Bundle:
    main_name: str
    main_text: str
    supporting: list[tuple[str, str]] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)

    def context(self) -> str:
        return "\n\n".join(f"=== Supporting file: {name} ===\n{text}" for name, text in self.supporting)


def _extension(name: str) -> str:
    return PurePosixPath(name).suffix.lower().lstrip(".")


def is_zip(data: bytes, filename: str) -> bool:
    return data[:2] == b"PK" and not filename.lower().endswith(".docx") and (
        filename.lower().endswith(".zip") or b"word/document.xml" not in data)


def safe_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members, total = [], 0
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/") or re.match(r"[A-Za-z]:", name) or "\x00" in name:
            raise ReadError("ZIP mein khatarnak file path hai, is liye ZIP reject kar di.")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ReadError("ZIP mein symlink hai, is liye ZIP reject kar di.")
        if info.is_dir() or name.startswith("__MACOSX/") or PurePosixPath(name).name in (".DS_Store", "Thumbs.db"):
            continue
        if info.flag_bits & 1:
            raise ReadError("ZIP par password laga hai.")
        if info.file_size > MAX_FILE_BYTES:
            raise ReadError("ZIP ke andar ek file bohot bari hai.")
        if info.file_size > 1_000_000 and info.file_size > MAX_RATIO * max(1, info.compress_size):
            raise ReadError("ZIP ka compression ratio mashkook hai, is liye reject kar di.")
        total += info.file_size
        members.append(info)
    if len(members) > MAX_FILES or total > MAX_TOTAL_BYTES:
        raise ReadError(f"ZIP bohot bari hai (max {MAX_FILES} files, {MAX_TOTAL_BYTES // 1024 // 1024} MB).")
    return members


def _score(name: str, text: str) -> int:
    score = sum(1 for pattern in SIGNALS if re.search(pattern, text, re.IGNORECASE))
    base = PurePosixPath(name).name.lower()
    if re.search(r"assignment|question|gdb", base):
        score += 3
    if re.search(r"solution|answer|sample|solved", base):
        score -= 4
    return score


def choose_main(files: dict[str, str], wanted: str = "") -> str:
    candidates = [n for n in files if _extension(n) in QUESTION_TYPES]
    wanted = wanted.lower()
    named = [n for n in candidates if wanted and PurePosixPath(n).name.lower() in wanted]
    if len(named) == 1:
        return named[0]
    if len(candidates) == 1:
        return candidates[0]
    ranked = sorted(candidates, key=lambda n: _score(n, files[n]), reverse=True)
    if ranked and _score(ranked[0], files[ranked[0]]) >= 2:
        if _score(ranked[0], files[ranked[0]]) - _score(ranked[1], files[ranked[1]]) >= 3:
            return ranked[0]
    names = ", ".join(PurePosixPath(n).name for n in (ranked or list(files))[:6])
    raise ReadError(f"Yeh tay nahi ho saka ke question file kaunsi hai ({names}). "
                    "ZIP par reply kar ke file ka naam likhein, maslan: !solve assignment question.pdf")


def load(data: bytes, filename: str, mimetype: str = "", wanted: str = "", max_pages: int = 300) -> Bundle:
    if not is_zip(data, filename):
        return Bundle(filename, read_text(data, filename, mimetype, max_pages))
    files: dict[str, str] = {}
    unread: list[str] = []
    seen: set[str] = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in safe_members(archive):
                name = info.filename.replace("\\", "/")
                if _extension(name) not in READABLE:
                    unread.append(name)
                    continue
                with archive.open(info) as member:
                    raw = member.read(MAX_FILE_BYTES + 1)
                if len(raw) > MAX_FILE_BYTES:
                    raise ReadError("ZIP ke andar ek file bohot bari hai.")
                try:
                    text = read_text(raw, name, "", max_pages, min_chars=1)
                except ReadError:
                    unread.append(name)
                    continue
                if _extension(name) in CODE_EXTENSIONS:
                    mark = hashlib.sha256(raw).hexdigest()
                else:
                    mark = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
                if mark not in seen:  # the same file twice, or as both PDF and TXT
                    seen.add(mark)
                    files[name] = text
    except zipfile.BadZipFile as err:
        raise ReadError("ZIP kharab hai, khul nahi rahi.") from err
    if not files:
        raise ReadError("ZIP mein parhne layak koi file nahi mili.")
    main = choose_main(files, wanted)
    return Bundle(main, files.pop(main), sorted(files.items()), unread)