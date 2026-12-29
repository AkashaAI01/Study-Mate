"""One list of blocks, written to both DOCX and PDF, so the two hold the same content."""

import re
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape

from backend.solver.checks import BLANK, blank_identity
from backend.solver.engine import Solution

Block = tuple[str, object]  # ("h1"|"h2"|"h3"|"p"|"bullet"|"number"|"code"|"table", value)

CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
ARABIC_RE = re.compile(r"[\u0600-\u06ff\u0750-\u077f]")


def _inline(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*|`([^`]+)`", lambda m: m.group(1) or m.group(2), text).strip()


def parse_markdown(text: str) -> list[Block]:
    blocks: list[Block] = []
    lines = CONTROL_RE.sub("", text).splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()
        if stripped.startswith("```"):
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i].expandtabs(4))
                i += 1
            blocks.append(("code", "\n".join(code)))
        elif stripped.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [_inline(c) for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                width = max(len(r) for r in rows)
                blocks.append(("table", [r + [""] * (width - len(r)) for r in rows]))
            continue
        elif match := re.match(r"(#{1,6})\s+(.*)", stripped):
            blocks.append(("h3", _inline(match.group(2))))
        elif match := re.match(r"[-*•]\s+(.*)", stripped):
            blocks.append(("bullet", _inline(match.group(1))))
        elif re.match(r"\d{1,3}[.)]\s+", stripped):
            blocks.append(("number", _inline(stripped)))  # keeps the model's own numbers
        elif stripped and not re.fullmatch(r"-{3,}|\*{3,}", stripped):
            blocks.append(("p", _inline(stripped)))
        i += 1
    return blocks


def build_blocks(solution: Solution, kind: str, course: str | None, fields: list[str] | None = None) -> list[Block]:
    """What goes into the submitted document: no notes about the program or the AI."""
    blocks: list[Block] = [("h1", f"{course + ' ' if course else ''}{kind} Solution")]
    if course:
        blocks.append(("p", f"Course code: {course}"))
    blocks += [("p", f"{label}: {BLANK}") for label in fields or []]
    for number, item in enumerate(solution.items, start=1):
        blocks.append(("h2", f"Question {number}" if len(solution.items) > 1 else "Question"))
        lines = blank_identity(CONTROL_RE.sub("", item.question)).splitlines()
        blocks += [("p", line.strip()) for line in lines if line.strip()]
        blocks.append(("h2", "Solution"))
        if item.error:
            blocks.append(("p", "NOT SOLVED"))
        else:
            blocks += parse_markdown(blank_identity(item.answer))
    if solution.references:
        blocks.append(("h2", "References"))
        blocks += [("bullet", r) for r in solution.references]
    return blocks


def write_txt(blocks: list[Block], path: Path) -> None:
    lines = []
    for kind, value in blocks:
        if kind == "table":
            lines += [" | ".join(row) for row in value]
        elif kind == "bullet":
            lines.append(f"- {value}")
        elif kind.startswith("h"):
            lines += ["", value]
        else:
            lines.append(value)
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def needs_urdu(blocks: list[Block]) -> bool:
    return bool(ARABIC_RE.search(str(blocks)))


def write_docx(blocks: list[Block], path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    document = Document()
    document.core_properties.author = ""
    document.core_properties.comments = ""
    for kind, value in blocks:
        if kind in ("h1", "h2", "h3"):
            document.add_heading(value, level=int(kind[1]) - 1)
        elif kind == "bullet":
            document.add_paragraph(value, style="List Bullet")
        elif kind == "code":
            run = document.add_paragraph().add_run(value)
            run.font.name, run.font.size = "Consolas", Pt(9)
        elif kind == "table":
            table = document.add_table(rows=len(value), cols=len(value[0]), style="Table Grid")
            for r, row in enumerate(value):
                for c, cell in enumerate(row):
                    table.cell(r, c).text = cell
        else:
            document.add_paragraph(value)
    footer = document.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    document.save(path)


def _fonts() -> tuple[str, str]:
    """A Unicode font if the computer has one (Windows or Linux), else the built-in ones."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    choices = {
        "AKText": ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
        "AKCode": ["C:/Windows/Fonts/consola.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"],
    }
    found = {}
    for name, paths in choices.items():
        for candidate in paths:
            if Path(candidate).is_file():
                pdfmetrics.registerFont(TTFont(name, candidate))
                found[name] = name
                break
    return found.get("AKText", "Helvetica"), found.get("AKCode", "Courier")


def write_pdf(blocks: list[Block], path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table

    text_font, code_font = _fonts()
    body = ParagraphStyle("p", fontName=text_font, fontSize=10.5, leading=15, spaceAfter=6)
    styles = {
        "h1": ParagraphStyle("h1", parent=body, fontSize=18, leading=23, spaceAfter=10),
        "h2": ParagraphStyle("h2", parent=body, fontSize=13.5, leading=18, spaceBefore=10),
        "h3": ParagraphStyle("h3", parent=body, fontSize=11.5, spaceBefore=6),
        "bullet": ParagraphStyle("b", parent=body, leftIndent=16, bulletIndent=4, spaceAfter=3),
    }
    code_style = ParagraphStyle("c", fontName=code_font, fontSize=8.5, leading=11, spaceAfter=8)
    document = SimpleDocTemplate(str(path), pagesize=A4, author="", title="Solution")
    story = []
    for kind, value in blocks:
        if kind == "code":
            lines = []
            for line in value.splitlines() or [""]:
                lines += textwrap.wrap(line, 88, drop_whitespace=False, replace_whitespace=False) or [""]
            story.append(Preformatted("\n".join(lines), code_style))
        elif kind == "table":
            rows = [[Paragraph(escape(c), body) for c in row] for row in value]
            table = Table(rows, colWidths=[document.width / len(value[0])] * len(value[0]), splitInRow=1)
            table.setStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")])
            story += [table, Spacer(1, 8)]
        elif kind == "bullet":
            story.append(Paragraph(escape(value), styles["bullet"], bulletText="•"))
        else:
            story.append(Paragraph(escape(value), styles.get(kind, body)))

    def page_number(canvas, doc):
        canvas.setFont(text_font, 9)
        canvas.drawCentredString(A4[0] / 2, 30, str(doc.page))

    document.build(story, onFirstPage=page_number, onLaterPages=page_number)