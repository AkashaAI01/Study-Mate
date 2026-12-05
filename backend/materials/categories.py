"""The four approved study-material categories, in one place.

The internal identifiers below are the ONLY valid values for
`Material.material_type`. The old identifiers (notes, assignment,
past_paper) are no longer accepted anywhere.
"""

import re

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


def book_code_from_filename(file_name: str) -> str | None:
    """Read the book code from the start of a file name: everything before the
    first space or dash, for example 'CS101 - Lecture 1.pdf' -> 'CS101'.
    The code must contain at least one digit, so 'Lecture 1.pdf' is not a code."""
    stem = re.sub(r"\.pdf$", "", file_name.strip(), flags=re.IGNORECASE)
    prefix = re.split(r"[\s-]", stem, maxsplit=1)[0]
    code = normalize_book_code(prefix)
    return code if code and any(ch.isdigit() for ch in code) else None


def title_from_filename(file_name: str, book_code: str) -> str:
    """'CS101 - Lecture 1.pdf' -> 'Lecture 1' (falls back to the whole name)."""
    stem = re.sub(r"\.pdf$", "", file_name.strip(), flags=re.IGNORECASE)
    rest = (
        stem[len(book_code) :].lstrip(" -_.")
        if stem.upper().startswith(book_code)
        else stem
    )
    return (rest or stem)[:120]