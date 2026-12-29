"""Turn an uploaded PDF, DOCX or TXT into plain text, keeping the line breaks."""

import io

from backend.solver.legacy_doc import MAGIC, doc_text


CODE_EXTENSIONS = {"cpp", "cc", "c", "h", "hpp", "java", "py", "js", "html", "css", "sql", "asm", "cs"}
TEXT_EXTENSIONS = CODE_EXTENSIONS | {"txt", "md", "csv", "json"}


class ReadError(Exception):
    """The message is safe to show in the group."""


def kind_of(data: bytes, filename: str, mimetype: str) -> str:
    name, mimetype = filename.lower(), mimetype.lower()
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == MAGIC and (name.endswith(".doc") or "msword" in mimetype):
        return "doc"
    # A ".doc" that is really a newer Word file is read as one.
    if data[:2] == b"PK" and (name.endswith((".docx", ".doc")) or "wordprocessingml" in mimetype):
        return "docx"
    if name.rsplit(".", 1)[-1] in TEXT_EXTENSIONS or mimetype.startswith("text/"):
        return "txt"
    raise ReadError("Sirf PDF, DOC, DOCX, TXT, code files aur in ki ZIP / RAR parh sakta hoon.")


def read_text(data: bytes, filename: str, mimetype: str = "", max_pages: int = 300, min_chars: int = 20) -> str:
    kind = kind_of(data, filename, mimetype)
    try:
        if kind == "pdf":
            text = _pdf(data, max_pages)
        elif kind == "doc":
            text = doc_text(data)
        elif kind == "docx":
            text = _docx(data)
        else:
            utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")
            text = data.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")
    except ReadError:
        raise
    except Exception as err:
        raise ReadError("File khul nahi saki. Shayad kharab ya password wali hai.") from err
    if len(text.strip()) < min_chars:
        raise ReadError("File mein parhne layak text nahi mila (scan/photo wali PDF abhi nahi parh sakta).")
    return text.strip()


def _pdf(data: bytes, max_pages: int) -> str:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass:
            raise ReadError("PDF par password laga hai.")
        if document.page_count > max_pages:
            raise ReadError(f"PDF mein {max_pages} se zyada pages hain.")
        return "\n".join(page.get_text() for page in document)


def _docx(data: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(data))
    lines = []
    for child in document.element.body.iterchildren():  # keeps tables in their place
        if child.tag.endswith("}p"):
            lines.append(Paragraph(child, document).text)
        elif child.tag.endswith("}tbl"):
            for row in Table(child, document).rows:
                lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(lines)