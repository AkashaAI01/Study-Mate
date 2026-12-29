"""!solve gdb / !solve assignment, with a fake AI model and a fake WhatsApp."""

import io
import json
import stat
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent.llm import LLMError, LLMResult
from backend.solver.analysis import make_plan, stated_formats, student_fields
from backend.solver.checks import BLANK, blank_identity, check_code
from backend.solver.engine import Pacer, Solver
from backend.solver.intake import load
from backend.solver.reader import ReadError
from backend.solver.service import SolveService
from backend.solver.splitter import split_long, split_questions
from backend.whatsapp.events import IncomingEvent
from backend.whatsapp.fake_adapter import FakeAdapter

TASK = (
    "CS201 Assignment No. 1\nTotal marks: 20\n"
    "Question No. 1: (a) Calculate the average of 10, 20 and 30. (b) Explain it. (10 marks)\n"
    "Question No. 2: Describe what a loop is. (10 marks)\n"
)
CODE = '#include <iostream>\nint main() { std::cout << "Hi"; return 0; }'


class SolverLLM:
    """Answers each of the solver's steps (analysis, review, code file, question)."""

    def __init__(self, analysis=None, review="PASS", fail_on="", cut_once=False, code=CODE):
        self.analysis, self.verdict, self.code = analysis or {}, review, code
        self.fail_on, self.cut, self.calls, self.sizes = fail_on, cut_once, [], []

    def complete(self, messages, max_tokens=1200, temperature=None):
        system, user = messages[0]["content"], messages[-1]["content"]
        self.sizes.append(sum(len(m["content"]) for m in messages) / 3.5 + max_tokens)
        if "ANALYSIS step" in system:
            return LLMResult(json.dumps(self.analysis))
        if "REVIEW step" in system:
            return LLMResult(self.verdict)
        self.calls.append(messages)
        if self.fail_on and self.fail_on in user:
            raise LLMError("limit")
        if "CODE FILE" in system:
            return LLMResult(f"```cpp\n{self.code}\n```")
        if self.cut:
            self.cut = False
            return LLMResult("First half.", finish_reason="length")
        return LLMResult(f"## Answer {len(self.calls)}\nAverage = 60 / 3 = 20\nStudent Name: Ali")


def solve(data, name="a.txt", llm=None, command="assignment", mimetype="text/plain"):
    """Upload a file, run the command, and keep what would have been sent."""
    adapter, llm = FakeAdapter(), llm or SolverLLM()
    files = {}

    def keep(chat_id, path, file_name, caption=None):
        with open(path, "rb") as handle:
            files[file_name] = handle.read()

    adapter.send_document = keep
    adapter.media[("g", "DOC")] = (data, mimetype)
    settings = SimpleNamespace(uploads_dir=tempfile.mkdtemp(), max_pdf_mb=20, max_pdf_pages=300)
    service = SolveService(
        adapter, settings, Solver(llm, "AK", pacer=Pacer(10**9)), submit=lambda f, *a: f(*a)
    )
    event = IncomingEvent(
        event_type="message", chat_id="g", is_group=True, provider_message_id="M1", sender_id="1@s.whatsapp.net",
        text="!solve", quoted_type="document", quoted_message_id="DOC", quoted_filename=name,
    )
    assert service.start(event, command, "") is None
    return SimpleNamespace(
        files=files, llm=llm, texts=[t for _, t in adapter.sent],
        emojis=[e for _, _, e in adapter.reactions],
    )


def make_zip(files: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_docx(text: str) -> bytes:
    from docx import Document

    document, buffer = Document(), io.BytesIO()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(buffer)
    return buffer.getvalue()


def docx_text(data: bytes) -> str:
    from docx import Document

    return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)


@pytest.mark.parametrize("kind", ["txt", "docx", "pdf"])
def test_zip_with_one_assignment(kind, tmp_path):
    if kind == "txt":
        data = TASK.encode()
    elif kind == "docx":
        data = make_docx(TASK)
    else:
        pytest.importorskip("pymupdf")
        from tests.helpers import make_pdf

        data = make_pdf(tmp_path / "a.pdf", [TASK]).read_bytes()
    result = solve(make_zip({f"assignment.{kind}": data}), "task.zip")
    assert list(result.files) == ["CS201_Assignment_Solution.docx"]  # not also a PDF
    assert result.emojis == ["⏳", "✅"]


def test_zip_reads_every_relevant_file_once():
    data = make_zip({
        "assignment.txt": TASK, "copy.txt": TASK, "helper.cpp": "int helper();",
        "notes.txt": "extra data 42", "logo.png": b"x",
    })
    bundle = load(data, "a.zip")
    assert bundle.main_name == "assignment.txt"
    assert [n for n, _ in bundle.supporting] == ["helper.cpp", "notes.txt"]
    assert bundle.unread == ["logo.png"]


def test_two_possible_assignments_are_not_guessed():
    data = make_zip({"assignment1.txt": TASK, "assignment2.txt": TASK.replace("CS201", "CS301")})
    with pytest.raises(ReadError):
        load(data, "a.zip")
    assert load(data, "a.zip", wanted="assignment2.txt").main_name == "assignment2.txt"


@pytest.mark.parametrize("name", ["../evil.txt", "/etc/passwd", "C:\\x.txt", "a/../../x.txt"])
def test_unsafe_zip_paths_are_rejected(name):
    with pytest.raises(ReadError):
        load(make_zip({name: TASK}), "a.zip")


def test_symlinks_and_zip_bombs_are_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        link = zipfile.ZipInfo("link.txt")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "/etc/passwd")
    with pytest.raises(ReadError):
        load(buffer.getvalue(), "a.zip")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("big.txt", "0" * 5_000_000)
    with pytest.raises(ReadError):
        load(bomb.getvalue(), "a.zip")


def test_required_cpp_gives_only_a_cpp_file():
    task = TASK + "Submit only a .cpp file. Word or PDF format is not accepted.\n"
    result = solve(make_zip({"assignment.txt": task}), "a.zip")
    assert list(result.files) == ["CS201_Assignment_Solution.cpp"]
    assert result.files["CS201_Assignment_Solution.cpp"].decode().strip() == CODE
    assert result.emojis[-1] == "✅"


def test_stated_formats_and_names():
    assert stated_formats("Upload your solution in MS Word file. PDF is not accepted.")[0] == ["docx"]
    assert stated_formats("The program reads marks from a text file.")[0] == []
    analysis = {"outputs": [{"filename": "main.cpp"}, {"filename": "report.docx"}]}
    plan = make_plan("Do it.", [analysis], "Assignment", "X")
    assert [o.filename for o in plan.outputs] == ["main.cpp", "report.docx"]
    zipped = make_plan("Submit a .zip file containing your .cpp file.", [], "Assignment", "X")
    assert zipped.zip_name == "X.zip" and [o.ext for o in zipped.outputs] == ["cpp"]


def test_an_unsupported_format_is_not_reported_as_success():
    result = solve((TASK + "Submit your solution as a PowerPoint .pptx file.").encode())
    assert result.emojis[-1] == "❌"


def test_questions_and_subparts_are_all_kept():
    preamble, questions = split_questions("Marks:\nQ1: 10 marks\nQ2: 10 marks\n" + TASK)
    assert len(questions) == 2 and "(b) Explain" in questions[0]
    result = solve(TASK.encode())
    text = docx_text(result.files["CS201_Assignment_Solution.docx"])
    assert "Question 1" in text and "Question 2" in text and "(b) Explain" in text


def test_student_fields_stay_blank():
    task = "Student Name:\nStudent ID:\n" + TASK
    assert student_fields(task) == ["Student Name", "Student ID"]
    text = docx_text(solve(task.encode()).files["CS201_Assignment_Solution.docx"])
    assert f"Student ID: {BLANK}" in text and "Ali" not in text and "AK" not in text
    assert "BC210200000" not in blank_identity("// Student ID: BC210200000", code=True)


def test_missing_information_is_reported():
    llm = SolverLLM(analysis={"missing": ["Figure 1 is referred to but absent"]})
    result = solve(TASK.encode(), llm=llm)
    assert result.emojis[-1] == "❌" and any("Figure 1" in t for t in result.texts)


def test_a_long_assignment_stays_inside_the_token_limit():
    text = "CS201\n" + "".join(f"Question {i}: " + "Explain this scenario. " * 80 + "\n" for i in range(1, 13))
    text += "Question 13: " + "A very long case study sentence. " * 1200
    assert " ".join(split_long(text, 1000)).split() == text.split()
    result = solve(text.encode())
    assert result.emojis[-1] == "✅" and max(result.llm.sizes) <= 8000
    assert "Question 13" in docx_text(result.files["CS201_Assignment_Solution.docx"])


def test_a_cut_off_answer_is_continued():
    llm = SolverLLM(cut_once=True)
    solution = Solver(llm, "AK", pacer=Pacer(10**9)).solve("Explain stacks.", course=None, kind="GDB")
    assert solution.items[0].answer.startswith("First half.") and len(llm.calls) == 2


@pytest.mark.parametrize("llm", [
    SolverLLM(review="FAIL: part (b) is missing"),
    SolverLLM(fail_on="what a loop is"),
])
def test_bad_or_missing_answers_are_not_success(llm):
    result = solve(TASK.encode(), llm=llm)
    assert result.emojis == ["⏳", "❌"]
    assert any("mukammal verify nahi" in t for t in result.texts)


def test_incomplete_code_is_caught():
    assert check_code("int main() { // your code here\n", "cpp")
    llm = SolverLLM(code="int main() { // TODO")
    result = solve((TASK + "Submit a .cpp file.").encode(), llm=llm)
    assert result.emojis[-1] == "❌"


def test_gdb_txt_is_answered_as_a_message():
    result = solve(b"CS101 GDB: Is cloud computing useful? Discuss in 100 words.", command="gdb")
    assert not result.files and result.emojis[-1] == "✅"
    assert any("Average" in t for t in result.texts)


def test_gdb_pdf_in_the_requested_format(tmp_path):
    pytest.importorskip("pymupdf")
    from tests.helpers import make_pdf

    data = make_pdf(tmp_path / "g.pdf", ["CS101 GDB. Submit your answer as a PDF file. Discuss RAM."])
    result = solve(data.read_bytes(), "g.pdf", command="gdb", mimetype="application/pdf")
    assert list(result.files) == ["CS101_GDB_Solution.pdf"]


@pytest.mark.parametrize("who", ["student", "admin", "owner"])
def test_only_admins_and_the_owner_can_solve(who):
    from tests.helpers import Stack

    stack = Stack()
    started = []
    stack.router._groups._solver = SimpleNamespace(
        start=lambda *args: started.append(args), note_document=lambda event: None
    )
    stack.as_owner("!ak on")
    send = {"student": stack.send, "admin": stack.as_admin, "owner": stack.as_owner}[who]
    send("!solve assignment")
    assert bool(started) is (who != "student")


def make_rar(files: dict) -> bytes:
    """A tiny uncompressed RAR, so the test needs no RAR program."""

    def block(kind: int, flags: int, body: bytes) -> bytes:
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head

    data = b"Rar!\x1a\x07\x00" + block(0x73, 0, bytes(6))
    for name, text in files.items():
        raw, encoded = text.encode(), name.encode()
        body = struct.pack(
            "<IIBIIBBHI", len(raw), len(raw), 2, zlib.crc32(raw), 0x58210000, 20, 0x30, len(encoded), 0x20
        )
        data += block(0x74, 0x8000, body + encoded) + raw
    return data


def test_rar_reads_the_assignment_and_supporting_files():
    pytest.importorskip("rarfile")
    bundle = load(make_rar({"assignment.txt": TASK, "helper.cpp": "int helper();"}), "a.rar")
    assert bundle.main_name == "assignment.txt" and "Question No. 2" in bundle.main_text
    assert [n for n, _ in bundle.supporting] == ["helper.cpp"]


def test_unsafe_rar_paths_are_rejected():
    pytest.importorskip("rarfile")
    with pytest.raises(ReadError):
        load(make_rar({"../evil.txt": TASK}), "a.rar")


def test_an_old_word_doc_is_read():
    data = (Path(__file__).parent / "fixtures" / "sample_assignment.doc").read_bytes()
    text = load(data, "a.doc").main_text
    assert "CS201 Assignment" in text and "Question No. 2" in text and "Cell B2" in text