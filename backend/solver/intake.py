"""Turn an upload (one file, a ZIP or a RAR) into the question file plus its supporting files.

Archive members are only ever read into memory: nothing is extracted to disk or executed."""

import hashlib
import io
import re
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from backend.solver.reader import CODE_EXTENSIONS, TEXT_EXTENSIONS, ReadError, read_text

MAX_FILES = 60
MAX_TOTAL_BYTES = 40 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_RATIO = 100
READABLE = {"pdf", "doc", "docx"} | TEXT_EXTENSIONS
QUESTION_TYPES = {"pdf", "doc", "docx", "txt", "md"}
# Where WinRAR and 7-Zip install on Windows; they are usually not on PATH.
WINDOWS_TOOLS = {
    "UNRAR_TOOL": r"C:\Program Files\WinRAR\UnRAR.exe",
    "SEVENZIP_TOOL": r"C:\Program Files\7-Zip\7z.exe",
}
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
    return data[:2] == b"PK" and not filename.lower().endswith((".docx", ".doc")) and (
        filename.lower().endswith(".zip") or b"word/document.xml" not in data)


def is_rar(data: bytes) -> bool:
    return data[:6] == b"Rar!\x1a\x07"


def _is_link(info) -> bool:
    if hasattr(info, "is_symlink"):  # RAR
        return info.is_symlink() or bool(getattr(info, "file_redir", None))
    return stat.S_ISLNK(info.external_attr >> 16)


def _is_locked(info) -> bool:
    if hasattr(info, "needs_password"):  # RAR
        return info.needs_password()
    return bool(info.flag_bits & 1)


def _rarfile():
    try:
        import rarfile
    except ImportError as err:
        raise ReadError("RAR parhne ke liye server par 'pip install rarfile' zaroori hai.") from err
    for setting, location in WINDOWS_TOOLS.items():
        if Path(location).is_file():
            setattr(rarfile, setting, location)
    return rarfile


def safe_members(archive) -> list:
    members, total = [], 0
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/") or re.match(r"[A-Za-z]:", name) or "\x00" in name:
            raise ReadError("Archive mein khatarnak file path hai, is liye archive reject kar di.")
        if _is_link(info):
            raise ReadError("Archive mein symlink hai, is liye archive reject kar di.")
        if info.is_dir() or name.startswith("__MACOSX/") or PurePosixPath(name).name in (".DS_Store", "Thumbs.db"):
            continue
        if _is_locked(info):
            raise ReadError("Archive par password laga hai.")
        if info.file_size > MAX_FILE_BYTES:
            raise ReadError("Archive ke andar ek file bohot bari hai.")
        if info.file_size > 1_000_000 and info.file_size > MAX_RATIO * max(1, info.compress_size):
            raise ReadError("Archive ka compression ratio mashkook hai, is liye reject kar di.")
        total += info.file_size
        members.append(info)
    if len(members) > MAX_FILES or total > MAX_TOTAL_BYTES:
        raise ReadError(f"Archive bohot bari hai (max {MAX_FILES} files, {MAX_TOTAL_BYTES // 1024 // 1024} MB).")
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
    if is_rar(data):
        rarfile = _rarfile()
        try:
            with rarfile.RarFile(io.BytesIO(data)) as archive:
                if archive.needs_password():
                    raise ReadError("RAR par password laga hai.")
                files, unread = _read_members(archive, max_pages)
        except rarfile.RarCannotExec as err:
            raise ReadError("RAR kholne wala program nahi mila. Server par 7-Zip ya WinRAR install karein.") from err
        except rarfile.Error as err:
            raise ReadError("RAR kharab hai ya khul nahi rahi.") from err
    elif is_zip(data, filename):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                files, unread = _read_members(archive, max_pages)
        except zipfile.BadZipFile as err:
            raise ReadError("ZIP kharab hai, khul nahi rahi.") from err
    else:
        return Bundle(filename, read_text(data, filename, mimetype, max_pages))
    if not files:
        raise ReadError("Archive mein parhne layak koi file nahi mili.")
    main = choose_main(files, wanted)
    return Bundle(main, files.pop(main), sorted(files.items()), unread)


def _read_members(archive, max_pages: int) -> tuple[dict[str, str], list[str]]:
    """ZIP and RAR alike: the same safety checks, and everything stays in memory."""
    files: dict[str, str] = {}
    unread: list[str] = []
    seen: set[str] = set()
    for info in safe_members(archive):
        name = info.filename.replace("\\", "/")
        if _extension(name) not in READABLE:
            unread.append(name)
            continue
        with archive.open(info) as member:
            raw = member.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ReadError("Archive ke andar ek file bohot bari hai.")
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
    return files, unread