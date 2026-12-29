"""Question-by-question solving, within the AI provider's token limits."""

import logging
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.agent.llm import LLM, LLMError
from backend.solver.analysis import ANALYSIS_PROMPT, parse_analysis
from backend.solver.checks import check_code
from backend.solver.prompt import CODE_PROMPT, REVIEW_PROMPT, SYSTEM_PROMPT
from backend.solver.splitter import split_long, split_questions, word_limit

logger = logging.getLogger(__name__)

CHARS_PER_TOKEN = 3.5  # a rough estimate, on the safe side
MAX_CONTINUATIONS = 4
MAX_QUESTIONS = 40


def tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


class Pacer:
    """Keeps our own use under the tokens-per-minute limit instead of hitting it."""

    def __init__(self, per_minute: int, sleep=time.sleep, clock=time.monotonic):
        self._limit, self._sleep, self._clock = per_minute, sleep, clock
        self._used: deque[tuple[float, int]] = deque()

    def wait_for(self, need: int) -> None:
        while True:
            now = self._clock()
            while self._used and now - self._used[0][0] >= 60:
                self._used.popleft()
            if not self._used or sum(n for _, n in self._used) + need <= self._limit:
                self._used.append((now, need))
                return
            self._sleep(max(1.0, 60 - (now - self._used[0][0])))


@dataclass
class Solved:
    question: str
    answer: str = ""
    error: str = ""
    warning: str = ""


@dataclass
class Solution:
    items: list[Solved] = field(default_factory=list)
    references: list[str] = field(default_factory=list)

    problems: list[str] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return sum(1 for item in self.items if item.error)


class Solver:
    def __init__(
        self,
        llm: LLM,
        name: str,
        max_tokens: int = 4500,
        tokens_per_minute: int = 8000,
        pacer: Pacer | None = None,
    ):
        self._llm = llm
        self._name = name
        self._max_tokens = max_tokens
        self._tpm = tokens_per_minute
        self._pacer = pacer or Pacer(tokens_per_minute)
        # Longest piece of task text in one request; the rest of the minute is for the answer.
        self.part_chars = max(2000, int((tokens_per_minute - max_tokens - 1500) * CHARS_PER_TOKEN))

    def plan(self, text: str) -> tuple[str, list[str]]:
        preamble, questions = split_questions(text)
        if len(questions) > MAX_QUESTIONS:
            raise LLMError(f"More than {MAX_QUESTIONS} questions; please send it in two files.")
        return preamble, questions

    def estimate_minutes(self, preamble: str, questions: list[str]) -> int:
        total = 0
        for question in questions:
            requests = max(1, len(split_long(question, self.part_chars)))
            total += requests * min(self._tpm, tokens(preamble) + 1500 + self._max_tokens // 2)
            total += tokens(question)
        return max(1, -(-total // self._tpm)) + 1

    def analyze(self, text: str) -> list[dict]:
        """The teacher's requirements, read from the whole task (in parts if long)."""
        found = []
        for part in split_long(text, self.part_chars):
            messages = [{"role": "system", "content": ANALYSIS_PROMPT}, {"role": "user", "content": part}]
            data = parse_analysis(self._ask(messages, cap=2500))
            if data is None:
                data = parse_analysis(self._ask(messages, cap=2500))
            if data is None:
                raise LLMError("The task instructions could not be analysed.")
            found.append(data)
        return found

    def fit(self, text: str, limit: int | None = None) -> str:
        """The text itself, or notes of all of it when it is too long for one request."""
        if len(text) <= (limit or self.part_chars // 2):
            return text
        return self._condense(SYSTEM_PROMPT.format(name=self._name, course="not stated", kind="task"), text)

    def review(self, question: str, answer: str, rules: str) -> str:
        """"" if it passes, else what is wrong."""
        content = f"Teacher's rules:\n{rules or 'none stated'}\n\nQuestion:\n{question}\n\nAnswer:\n{answer}"
        try:
            verdict = self._ask([{"role": "system", "content": REVIEW_PROMPT}, {"role": "user", "content": content}], cap=2000)
        except LLMError:
            return "review nahi ho saka"
        verdict = verdict.strip()
        if verdict.upper().startswith("PASS"):
            return ""
        return verdict.removeprefix("FAIL:").strip()[:300] or "review fail"

    def write_code(self, task: str, filename: str, language: str, rules: str) -> tuple[str, list[str]]:
        """(the file's content, what is still wrong with it)."""
        ext = filename.rsplit(".", 1)[-1].lower()
        messages = [
            {"role": "system", "content": CODE_PROMPT.format(language=language or ext, filename=filename)},
            {"role": "user", "content": task},
        ]
        code, problems = "", ["code nahi bana"]
        for _ in range(2):  # one correction
            reply = self._ask(messages)
            blocks = re.findall(r"```[^\n]*\n(.*?)```", reply, re.DOTALL)
            code = (max(blocks, key=len) if blocks else reply).strip() + "\n"
            problems = check_code(code, ext)
            verdict = self.review(task, code, rules)
            if verdict:
                problems.append(verdict)
            if not problems:
                break
            messages = messages[:2] + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": "Fix these problems and return the whole file: " + "; ".join(problems)},
            ]
        return code, problems

    def _ask(self, messages: list[dict], cap: int | None = None) -> str:
        """One answer, continued if the model ran out of room."""
        answer, turn = "", list(messages)
        for _ in range(MAX_CONTINUATIONS + 1):
            used = sum(tokens(m["content"]) for m in turn)
            room = min(cap or self._max_tokens, self._tpm - used - 200)
            if room < 800:
                raise LLMError("This question is too large for the current token limit.")
            self._pacer.wait_for(used + room)
            result = self._llm.complete(turn, max_tokens=room)
            joiner = "\n" if answer else ""
            answer += joiner + result.text
            if result.finish_reason != "length":
                return answer
            turn = messages + [
                {"role": "assistant", "content": answer[-4000:]},
                {"role": "user", "content": "Continue exactly where you stopped. Do not repeat anything."},
            ]
        raise LLMError("The answer was still unfinished after several continuations.")

    def _condense(self, system: str, text: str) -> str:
        """Notes of a very long text, part by part, so nothing is silently dropped."""
        notes = []
        for part in split_long(text, self.part_chars):
            notes.append(
                self._ask(
                    [
                        {"role": "system", "content": system},
                        {
                            "role": "user",
                            "content": "This is one part of a long task. Do not solve it yet. Copy out every "
                            "question, instruction, number and fact needed to solve it, briefly.\n\n" + part,
                        },
                    ]
                )
            )
        joined = "\n".join(notes)
        if len(joined) > self.part_chars:
            raise LLMError("This question is too long to process reliably; please split the file.")
        return joined

    def solve(
        self,
        text: str,
        *,
        course: str | None,
        kind: str,
        retrieve: Callable[[str], list] | None = None,
        rules: str = "",
        context: str = "",
    ) -> Solution:
        preamble, questions = self.plan(text)
        system = SYSTEM_PROMPT.format(name=self._name, course=course or "not stated", kind=kind)
        solution = Solution()
        previous, failures = "", 0
        if len(preamble) > self.part_chars // 2:
            preamble = self._condense(system, preamble)
        rules = self.fit(rules, self.part_chars // 4) if rules else ""
        context = self.fit(context, self.part_chars // 3) if context else ""
        for number, question in enumerate(questions, start=1):
            item = Solved(question)
            solution.items.append(item)
            if failures >= 2:  # the service is down or the daily limit is used up
                item.error = "Not attempted: the AI service kept failing."
                continue
            try:
                body = question
                if len(preamble) + len(rules) + len(context) + len(body) > self.part_chars:
                    body = self._condense(system, body)
                hits = retrieve(question[:1500]) if retrieve else []
                excerpts = "\n\n".join(f"({h.title}, page {h.page})\n{h.text}" for h in hits)
                parts = []
                if preamble:
                    parts.append("General instructions of this task:\n" + preamble)
                if rules:
                    parts.append("Teacher's rules (apply to this question where relevant):\n" + rules)
                if context:
                    parts.append("Files supplied with the task:\n" + context)
                if excerpts:
                    parts.append(f"<handout>\n{excerpts}\n</handout>")
                if previous:
                    parts.append("End of your previous answer (only for follow-up questions):\n" + previous)
                parts.append("Solve this completely:\n" + body)
                messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": "\n\n".join(parts)},
                ]
                item.answer = self._ask(messages)
                limit = word_limit(question) or (word_limit(text) if kind == "GDB" else None)
                if limit and len(item.answer.split()) > limit:
                    item.answer = self._ask(
                        messages
                        + [
                            {"role": "assistant", "content": item.answer},
                            {"role": "user", "content": f"Rewrite it in at most {limit} words, keeping every sub-part."},
                        ]
                    )
                    if len(item.answer.split()) > limit:
                        item.warning = f"This answer is longer than the {limit}-word limit; shorten it."
                verdict = self.review(body, item.answer, rules)
                if verdict:
                    item.answer = self._ask(messages + [
                        {"role": "assistant", "content": item.answer},
                        {"role": "user", "content": "A reviewer found problems. Give the whole corrected answer: " + verdict},
                    ])
                    verdict = self.review(body, item.answer, rules)
                if verdict:
                    solution.problems.append(f"Q{number}: {verdict}")
                if "MISSING INFORMATION:" in item.answer.upper():
                    solution.problems.append(f"Q{number}: zaroori maloomat task mein nahi")
                if item.warning:
                    solution.problems.append(f"Q{number}: word limit se lamba")
                if any(other is not item and other.answer == item.answer for other in solution.items):
                    solution.problems.append(f"Q{number}: jawab kisi aur sawal jaisa hi hai")
                for hit in hits:
                    reference = f"{hit.title}, page {hit.page}"
                    if reference not in solution.references:
                        solution.references.append(reference)
                previous, failures = item.answer[-1200:], 0
            except LLMError as err:
                logger.warning("solve: one question failed: %s", err)
                item.error, item.answer = str(err), ""
                failures += 1
        return solution