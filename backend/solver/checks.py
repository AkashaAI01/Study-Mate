"""Checks on what is about to be sent. Nothing here ever runs generated code."""

import re
from pathlib import Path

BLANK = "__________________"
LABEL = r"student(?:'s)? name|student id|vu ?id|roll (?:no\.?|number)|registration (?:no\.?|number)"
FIELD_LINE_RE = re.compile(rf"^(\W{{0,6}}(?:{LABEL}))\b\s*[:\-|=].*$", re.IGNORECASE | re.MULTILINE)
COMMENT_FIELD_RE = re.compile(rf"^(\s*(?://|#|/\*|\*|--|;).*?(?:{LABEL}))\b\s*[:\-=].*?(\*/)?$", re.IGNORECASE | re.MULTILINE)
VU_ID_RE = re.compile(r"\b(?:BC|MC|MS|BS)\d{9}\b", re.IGNORECASE)
BRANDING_RE = re.compile(r"^.*(?:\b(?:generated|prepared|solved|written|created) by (?:AK|an AI)\b|\bas an AI\b).*\n?", re.IGNORECASE | re.MULTILINE)
PLACEHOLDER_RE = re.compile(r"your (?:code|logic|implementation) here|rest of (?:the )?(?:code|program)|\bTODO\b|(?://|#)\s*\.\.\.", re.IGNORECASE)
BRACE_LANGUAGES = {"cpp", "cc", "c", "h", "hpp", "java", "js", "cs", "css"}


def blank_identity(text: str, code: bool = False) -> str:
    if code:
        text = COMMENT_FIELD_RE.sub(lambda m: f"{m.group(1)}: {BLANK}{' */' if m.group(2) else ''}", text)
    else:
        text = BRANDING_RE.sub("", FIELD_LINE_RE.sub(lambda m: f"{m.group(1)}: {BLANK}", text))
    return VU_ID_RE.sub(BLANK, text)


def check_code(code: str, ext: str) -> list[str]:
    """Cheap signs of broken or unfinished code. This is not compiling or running it."""
    if len(code.strip()) < 15:
        return ["code file khali hai"]
    problems = []
    if "```" in code:
        problems.append("code file mein markdown reh gaya")
    if PLACEHOLDER_RE.search(code):
        problems.append("code adhoora lagta hai (placeholder)")
    if ext == "py":
        try:
            compile(code, "solution.py", "exec")  # syntax check only, nothing runs
        except (SyntaxError, ValueError):
            problems.append("Python syntax error")
    elif ext in BRACE_LANGUAGES:
        bare = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', "", code, flags=re.DOTALL)
        if any(bare.count(a) != bare.count(b) for a, b in ("{}", "()", "[]")):
            problems.append("brackets match nahi karte")
    return problems


def check_file(path: Path) -> list[str]:
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return [f"{path.name} khali hai"]
        if path.suffix == ".docx":
            from docx import Document

            document = Document(path)
            if not (any(p.text.strip() for p in document.paragraphs) or document.tables):
                return [f"{path.name} mein koi content nahi"]
        elif path.suffix == ".pdf":
            data = path.read_bytes()
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                return [f"{path.name} kharab hai"]
    except Exception:
        return [f"{path.name} khul nahi saki"]
    return []