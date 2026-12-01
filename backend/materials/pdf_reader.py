from dataclasses import dataclass
from pathlib import Path

import pymupdf

MIN_CHARS_PER_PAGE = 20  # less text than this per page on average = probably a scan
CHUNK_CHARS = 500  # the embedding model reads about 128 tokens, so chunks stay short
CHUNK_OVERLAP = 80


class PdfError(Exception):
    """The file cannot be accepted. The message is safe to show to the uploader."""


@dataclass(frozen=True)
class PdfContent:
    pages: list[str]  # text of each page; pages[0] is page 1

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def total_chars(self) -> int:
        return sum(len(p) for p in self.pages)


@dataclass(frozen=True)
class Chunk:
    index: int  # position in the whole document
    page: int  # 1-based page number, used for citations
    text: str


def _clean(text: str) -> str:
    return " ".join(text.split())


def read_pdf(path: Path, max_bytes: int, max_pages: int) -> PdfContent:
    """Check that a file really is an acceptable PDF and extract its text."""
    size = path.stat().st_size
    if size == 0:
        raise PdfError("The file is empty.")
    if size > max_bytes:
        raise PdfError(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise PdfError("This is not a PDF file.")
    try:
        document = pymupdf.open(path)
    except Exception as err:
        raise PdfError("The PDF could not be opened. It may be damaged.") from err
    with document:
        if document.needs_pass or document.is_encrypted:
            raise PdfError("The PDF is password-protected.")
        if document.page_count > max_pages:
            raise PdfError(f"The PDF has more than {max_pages} pages.")
        try:
            pages = [_clean(page.get_text()) for page in document]
        except Exception as err:
            raise PdfError("The text of this PDF could not be read.") from err
    return PdfContent(pages)


def looks_scanned(content: PdfContent) -> bool:
    """A PDF made of page photos has almost no text; it needs OCR (a later version)."""
    return (
        content.page_count == 0
        or content.total_chars < MIN_CHARS_PER_PAGE * content.page_count
    )


def chunk_text(
    text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """Cut text into pieces of about `size` characters that overlap a little,
    breaking at spaces so words are not split."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind(" ", start + size // 2, end)
            if cut > start:
                end = cut
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
        space = text.find(" ", start, end)
        if space != -1:
            start = space + 1  # begin on a whole word
    return pieces


def chunk_pages(pages: list[str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for number, text in enumerate(pages, start=1):
        for piece in chunk_text(text):
            chunks.append(Chunk(index=len(chunks), page=number, text=piece))
    return chunks
