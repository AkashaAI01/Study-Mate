"""!solve gdb / !solve assignment, with a fake AI model and a fake WhatsApp."""

import pytest

from backend.agent.llm import LLMError, LLMResult
from backend.solver.engine import Pacer, Solver
from backend.solver.service import SolveService
from backend.solver.splitter import find_course_code, split_long, split_questions
from tests.helpers import GROUP, Stack, make_pdf

TASK = (
    "CS201 Assignment No. 1\nTotal marks: 20\n"
    "Question No. 1: Calculate the average of 10, 20 and 30. (10 marks)\n"
    "Question No. 2: Write a C++ program that prints your name. (10 marks)\n"
)
ANSWER = "## Answer\nAverage = 60 / 3 = 20\n\n```\nint main() { return 0; }\n```\n| a | b |\n|---|---|\n| 1 | 2 |"


class SolverLLM:
    def __init__(self, fail_on: str = "", cut_once: bool = False):
        self.calls, self.fail_on, self.cut = [], fail_on, cut_once

    def complete(self, messages, max_tokens=1200, temperature=None):
        self.calls.append(messages)
        if self.fail_on and self.fail_on in messages[-1]["content"]:
            raise LLMError("limit")
        if self.cut:
            self.cut = False
            return LLMResult("First half.", finish_reason="length")
        return LLMResult(ANSWER, finish_reason="stop")


def make_solver(llm):
    return Solver(llm, "AK", pacer=Pacer(10**9))


def ready(llm=None):
    stack = Stack()
    stack.llm_solver = llm or SolverLLM()
    service = SolveService(
        stack.adapter, stack.settings, make_solver(stack.llm_solver),
        submit=lambda function, *args: function(*args),  # no thread in tests
    )
    stack.router._groups._solver = service
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    stack.adapter.reactions.clear()
    return stack


def emojis(stack):
    return [emoji for _, _, emoji in stack.adapter.reactions]


def upload(stack, data: bytes, name: str, mimetype: str, message_id="DOC1"):
    stack.adapter.media[(GROUP, message_id)] = (data, mimetype)
    stack.send(None, message_type="document", media_filename=name, provider_message_id=message_id)


def test_questions_are_split_and_none_is_lost():
    preamble, questions = split_questions(TASK)
    assert "Total marks" in preamble and len(questions) == 2
    text = "word " * 5000
    assert " ".join(split_long(text, 1000)).split() == text.split()
    assert find_course_code("cs201 assignment") == "CS201"


@pytest.mark.parametrize("kind", ["txt", "pdf"])
def test_admin_gets_word_and_pdf(kind, tmp_path):
    stack = ready()
    if kind == "txt":
        upload(stack, TASK.encode(), "a.txt", "text/plain")
    else:
        data = make_pdf(tmp_path / "a.pdf", [TASK]).read_bytes()
        upload(stack, data, "a.pdf", "application/pdf")
    stack.as_admin("!solve assignment")
    assert [name for _, _, name in stack.adapter.documents] == [
        "CS201_Assignment_Solution.docx", "CS201_Assignment_Solution.pdf",
    ]
    assert emojis(stack) == ["⏳", "✅"]
    assert len(stack.llm_solver.calls) == 2


def test_a_typed_gdb_is_solved():
    stack = ready()
    stack.as_admin("!solve gdb CS101 Is cloud computing better than local servers? Discuss.")
    assert stack.adapter.documents[0][2] == "CS101_GDB_Solution.docx"


def test_a_student_cannot_solve():
    stack = ready()
    upload(stack, TASK.encode(), "a.txt", "text/plain")
    stack.send("!solve assignment")
    assert not stack.adapter.documents and not stack.llm_solver.calls
    assert emojis(stack) == ["❌"]


def test_one_failed_question_is_reported():
    stack = ready(SolverLLM(fail_on="C++ program"))
    upload(stack, TASK.encode(), "a.txt", "text/plain")
    stack.as_admin("!solve assignment")
    assert emojis(stack) == ["⏳", "❌"]
    assert stack.adapter.documents  # the solved part is still sent, marked incomplete


def test_missing_file_fails_cleanly():
    stack = ready()
    stack.as_admin("!solve assignment", quoted_type="document", quoted_message_id="GONE")
    assert emojis(stack) == ["⏳", "❌"] and not stack.adapter.documents


def test_a_cut_off_answer_is_continued():
    llm = SolverLLM(cut_once=True)
    solution = make_solver(llm).solve("Explain stacks in detail please.", course=None, kind="GDB")
    assert solution.items[0].answer.startswith("First half.")
    assert len(llm.calls) == 2