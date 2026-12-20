"""The four approved study-material categories, in one place.

The internal identifiers below are the ONLY valid values for
`Material.material_type`. The old identifiers (notes, assignment,
past_paper) are no longer accepted anywhere.
"""

import re
from dataclasses import dataclass

MATERIAL_TYPES = {
    "handouts",
    "midterm_files",
    "final_term_files",
    "assignments",
}

# What people see in WhatsApp.
CATEGORY_LABELS = {
    "handouts": "Handouts",
    "midterm_files": "Midterm Files",
    "final_term_files": "Final Term Files",
    "assignments": "Assignments",
}

# Where each category lives inside the existing Google Drive structure
# (Study Materials/<path>). Documentation only: the real lookup uses folder IDs.
DRIVE_PATHS = {
    "handouts": "Notes/Handouts",
    "midterm_files": "Notes/Midterm Files",
    "final_term_files": "Notes/Final Term Files",
    "assignments": "Assignments",
}

# The numbered `!notes <book_code>` menu (assignments are not part of that menu).
MENU_CHOICES = {
    "1": "handouts",
    "2": "midterm_files",
    "3": "final_term_files",
}

_BOOK_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{1,19}")


def normalize_book_code(text: str | None) -> str | None:
    """'cs101' -> 'CS101'. Returns None if it is not a usable book code
    (2-20 letters, digits, '-' or '_', no spaces)."""
    code = (text or "").strip().upper()
    return code if _BOOK_CODE.fullmatch(code) else None


def file_matches_book_code(file_name: str, book_code: str) -> bool:
    """True if the file name STARTS with the book code, for example
    'CS301 - Lecture 1.pdf', 'cs301_midterm.pdf' or 'CS301.pdf' for CS301.
    'CS3010 notes.pdf' does not match CS301 (a letter or digit may not follow)."""
    code = normalize_book_code(book_code)
    if code is None:
        return False
    stem = re.sub(r"\.pdf$", "", file_name.strip(), flags=re.IGNORECASE).upper()
    return re.match(re.escape(code) + r"(?![A-Z0-9])", stem) is not None

# ---- plain-words requests: "CS101 midterm", "midterm files CS101 MTH101", ... -----------------
MAX_BOOK_CODES_PER_REQUEST = 8  # one request may name this many books

# A course code as people write it in a chat: letters then digits (CS101, MTH202, ACC311).
# Stricter than normalize_book_code on purpose: a plain sentence must never turn an ordinary
# word like "hello" into a library search.
_COURSE_CODE = re.compile(r"[A-Za-z]{2,6}\d{2,5}[A-Za-z]?")

# How people spell the three categories, rewritten to one word each (applied to lower case).
_SPELLINGS = (
    (re.compile(r"\bmid[\s_-]*terms?\b"), "midterm"),
    (re.compile(r"\bfinal[\s_-]*terms?\b"), "finalterm"),
    (re.compile(r"\bhand[\s_-]*outs?\b"), "handouts"),
    (re.compile(r"\bfinals?\b"), "finalterm"),
)
REQUEST_CATEGORY_WORDS = {"midterm", "finalterm", "handouts"}  # also the command names
_LINKING_WORDS = {"and", "&", "aur", "or"}  # "CS101 and MTH101", "CS101 aur MTH101"
_MAX_REQUEST_CHARS = 200
_MAX_REQUEST_WORDS = 16


@dataclass(frozen=True)
class MaterialRequest:
    """What a member asked for: one category (named like its command) and the book codes,
    upper case, without repeats, in the order they were written."""

    command: str  # "midterm", "finalterm" or "handouts"
    codes: tuple[str, ...]


def _words(text: str) -> list[str]:
    lowered = text.lower()
    for pattern, word in _SPELLINGS:
        lowered = pattern.sub(word, lowered)
    words = [w.strip(".!?:;'\"()[]") for w in re.split(r"[\s,;]+", lowered)]
    return [w for w in words if w and w not in _LINKING_WORDS]


def parse_material_request(text: str | None) -> MaterialRequest | None:
    """Understand the short, plain forms (no "!" needed), in any letter case:

        CS101 midterm      CS101 midterm files      midterm CS101      midterm files CS101
        CS101 finalterm    finalterm files CS101    CS101 handouts     handouts CS101

    Several books may be named on one side of the category word: "CS101 MTH101 midterm files".
    Anything else returns None, so an ordinary sentence never starts a file search.
    """
    text = (text or "").strip()
    if not text or text.startswith("!") or len(text) > _MAX_REQUEST_CHARS:
        return None
    words = _words(text)
    if not words or len(words) > _MAX_REQUEST_WORDS:
        return None
    at = [i for i, w in enumerate(words) if w in REQUEST_CATEGORY_WORDS]
    if len(at) != 1:
        return None
    category = at[0]
    before, after = words[:category], words[category + 1 :]
    if after and after[0] in {"file", "files"}:
        after = after[1:]  # "midterm files CS101" / "CS101 midterm files"
    if bool(before) == bool(after):  # codes on both sides, or on neither
        return None
    named = before or after
    if not all(_COURSE_CODE.fullmatch(word) for word in named):
        return None
    codes = tuple(dict.fromkeys(word.upper() for word in named))
    return MaterialRequest(words[category], codes)