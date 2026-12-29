"""Split a task into questions, and long text into parts. Nothing is ever cut off."""

import re

QUESTION_RE = re.compile(
    r"^[ \t]*(?:question[ \t]*(?:no\.?|number|#)?|q[ \t]*\.?[ \t]*(?:no\.?)?)[ \t]*[:#.\-]?[ \t]*\d{1,2}\b",
    re.IGNORECASE | re.MULTILINE,
)
COURSE_RE = re.compile(r"(?<![A-Za-z])([A-Za-z]{2,4})[ \-]?(\d{3})(?!\d)")
NOT_COURSES = {"NO", "OF", "IN", "TO", "ON", "AT", "IS", "Q"}
WORD_LIMIT_RE = re.compile(
    r"(?:(?:not (?:be )?(?:more|exceed(?:ing)?) than|maximum(?: of)?|max\.?|word limit[^\d\n]{0,20}|up ?to|within)\s*(\d{2,4})(?:\s*words?)?"
    r"|(\d{2,4})\s*words?\s*(?:maximum|max|only|limit))",
    re.IGNORECASE,
)


def split_questions(text: str) -> tuple[str, list[str]]:
    """(instructions before the first question, the questions). No headings: one task."""
    starts = [m.start() for m in QUESTION_RE.finditer(text)]
    if not starts:
        return "", [text.strip()]
    preamble = text[: starts[0]].strip()
    blocks = [text[a:b].strip() for a, b in zip(starts, starts[1:] + [len(text)])]
    merged, carry = [], ""
    for block in blocks:
        block = f"{carry}\n{block}".strip()
        if len(block) < 25:  # a bare heading: keep it with what follows
            carry = block
            continue
        merged.append(block)
        carry = ""
    if carry:
        merged.append(carry)
    # The same number twice (a marks list, then the question) is one question.
    numbered: dict[str, str] = {}
    for block in merged:
        head = QUESTION_RE.match(block)
        key = re.sub(r"\D", "", head.group(0)) if head else block
        numbered[key] = f"{numbered[key]}\n{block}" if key in numbered else block
    return preamble, list(numbered.values())


def split_long(text: str, size: int) -> list[str]:
    """Parts of at most `size` characters, cut at line or word breaks."""
    parts = []
    text = text.strip()
    while len(text) > size:
        cut = text.rfind("\n", size // 2, size)
        if cut < 0:
            cut = text.rfind(" ", size // 2, size)
        cut = cut if cut > 0 else size
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        parts.append(text)
    return parts


def find_course_code(*texts: str) -> str | None:
    for text in texts:
        for match in COURSE_RE.finditer(text or ""):
            letters = match.group(1).upper()
            if letters not in NOT_COURSES:
                return letters + match.group(2)
    return None


def word_limit(text: str) -> int | None:
    match = WORD_LIMIT_RE.search(text)
    return int(match.group(1) or match.group(2)) if match else None