"""Question-by-question solving, within the AI provider's token limits."""

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.agent.llm import LLM, LLMError
from backend.solver.prompt import SYSTEM_PROMPT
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

    def _ask(self, messages: list[dict]) -> str:
        """One answer, continued if the model ran out of room."""
        answer, turn = "", list(messages)
        for _ in range(MAX_CONTINUATIONS + 1):
            used = sum(tokens(m["content"]) for m in turn)
            room = min(self._max_tokens, self._tpm - used - 200)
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
    ) -> Solution:
        preamble, questions = self.plan(text)
        system = SYSTEM_PROMPT.format(name=self._name, course=course or "not stated", kind=kind)
        solution = Solution()
        previous, failures = "", 0
        if len(preamble) > self.part_chars // 2:
            preamble = self._condense(system, preamble)
        for question in questions:
            item = Solved(question)
            solution.items.append(item)
            if failures >= 2:  # the service is down or the daily limit is used up
                item.error = "Not attempted: the AI service kept failing."
                continue
            try:
                body = question
                if len(preamble) + len(body) > self.part_chars:
                    body = self._condense(system, body)
                hits = retrieve(question[:1500]) if retrieve else []
                excerpts = "\n\n".join(f"({h.title}, page {h.page})\n{h.text}" for h in hits)
                parts = []
                if preamble:
                    parts.append("General instructions of this task:\n" + preamble)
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