"""Study-material commands: !notes menu, the four direct commands, access control."""

from pathlib import Path

from backend.agent import replies
from backend.core.pending import PendingSelections
from backend.whatsapp.adapter import AdapterError
from backend.whatsapp.group_handler import safe_filename
from tests.helpers import (
    GROUP,
    STUDENT2_LID,
    STUDENT2_PN,
    Stack,
)

GROUP_B = "120363000000000002@g.us"


def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    return stack


def library() -> Stack:
    """A stack with one BIO101 file in each of the four categories."""
    stack = ready()
    stack.add_material(
        ["Handout text about cells."], "Cells Handout", material_type="handouts"
    )
    stack.add_material(
        ["Midterm 2024 questions."], "Midterm 2024", material_type="midterm_files"
    )
    stack.add_material(
        ["Final 2024 questions."], "Final 2024", material_type="final_term_files"
    )
    stack.add_material(
        ["Assignment one sheet."], "Assignment 1", material_type="assignments"
    )
    return stack


def sent_names(stack: Stack) -> list[str]:
    return [d[2] for d in stack.adapter.documents]


def as_student2(stack: Stack, text: str) -> None:
    stack.send(
        text,
        sender_id=STUDENT2_PN,
        sender_alt_id=STUDENT2_LID,
        raw_participant=STUDENT2_LID,
    )


# ---- the !notes menu -------------------------------------------------------
def test_notes_shows_the_study_material_menu():
    stack = ready()
    stack.send("!notes CS101")
    menu = stack.replies[-1]
    assert "Study Material Menu" in menu and "CS101" in menu
    assert "1. Handouts" in menu and "2. Midterm Files" in menu
    assert "3. Final Term Files" in menu
    assert "Assignments" not in menu


def test_notes_needs_a_valid_book_code():
    stack = ready()
    stack.send("!notes")
    stack.send("!notes ???")
    stack.send("!notes cs 101")
    assert stack.replies == [
        replies.notes_usage(),
        replies.invalid_book_code(),
        replies.notes_usage(),
    ]


def test_replies_1_2_3_pick_the_matching_category():
    for choice, expected in (
        ("1", "Cells Handout.pdf"),
        ("2", "Midterm 2024.pdf"),
        ("3", "Final 2024.pdf"),
    ):
        stack = library()
        stack.send("!notes BIO101")
        stack.send(choice)
        assert sent_names(stack) == [expected]


def test_the_menu_belongs_to_the_person_who_asked():
    stack = library()
    stack.send("!notes BIO101")  # the first student asks
    as_student2(stack, "1")  # somebody else answers: nothing happens
    assert stack.adapter.documents == []
    stack.send("1")  # the asker answers
    assert sent_names(stack) == ["Cells Handout.pdf"]


def test_a_choice_works_only_once_and_needs_a_menu():
    stack = library()
    stack.send("1")  # no menu was shown
    assert stack.adapter.documents == []
    stack.send("!notes BIO101")
    stack.send("1")
    stack.send("1")  # the menu was already used
    assert len(stack.adapter.documents) == 1


def test_other_numbers_do_not_pick_anything():
    stack = library()
    stack.send("!notes BIO101")
    stack.send("4")
    stack.send("one")
    assert stack.adapter.documents == []


def test_an_old_menu_expires():
    stack = library()
    now = [1000.0]
    stack.router._groups._pending = PendingSelections(120, clock=lambda: now[0])
    stack.send("!notes BIO101")
    now[0] += 121  # two minutes later the menu is stale
    stack.send("1")
    assert stack.adapter.documents == []
    stack.send("!notes BIO101")
    now[0] += 60  # still fresh
    stack.send("1")
    assert sent_names(stack) == ["Cells Handout.pdf"]


def test_pending_selections_are_per_group_and_per_user_and_expire():
    now = [0.0]
    pending = PendingSelections(120, clock=lambda: now[0])
    pending.set(GROUP, "alice", "CS101")
    assert pending.take(GROUP_B, "alice") is None
    assert pending.take(GROUP, "bob") is None
    assert pending.has(GROUP, "alice")
    assert pending.take(GROUP, "alice") == "CS101"
    assert pending.take(GROUP, "alice") is None
    pending.set(GROUP, "alice", "CS101")
    now[0] = 120
    assert pending.take(GROUP, "alice") is None


# ---- direct commands -------------------------------------------------------
def test_each_direct_command_searches_only_its_own_category():
    cases = {
        "!handouts BIO101": "Cells Handout.pdf",
        "!midterm files BIO101": "Midterm 2024.pdf",
        "!finalterm files BIO101": "Final 2024.pdf",
        "!assignments BIO101": "Assignment 1.pdf",
        "!assignment BIO101": "Assignment 1.pdf",  # old singular spelling
        "!handouts bio101": "Cells Handout.pdf",  # the code is not case sensitive
    }
    for command, expected in cases.items():
        stack = library()
        stack.send(command)
        assert sent_names(stack) == [expected], command


def test_direct_commands_without_a_code_explain_how_to_write_them():
    stack = ready()
    for command in ("handouts", "midterm files", "finalterm files", "assignments"):
        stack.send(f"!{command}")
    assert stack.replies == [
        replies.material_usage("handouts"),
        replies.material_usage("midterm"),
        replies.material_usage("finalterm"),
        replies.material_usage("assignments"),
    ]
    stack.send("!handouts ???")
    assert stack.replies[-1] == replies.invalid_book_code()
    assert stack.adapter.documents == []


def test_the_book_code_filters_the_files():
    stack = ready()
    stack.add_material(["Biology handout."], "Biology", book_code="BIO101")
    stack.add_material(["Chemistry handout."], "Chemistry", book_code="CHEM202")
    stack.send("!handouts CHEM202")
    assert sent_names(stack) == ["Chemistry.pdf"]


def test_missing_materials_get_a_helpful_answer():
    stack = library()
    stack.send("!handouts XYZ999")
    assert stack.replies[-1] == replies.materials_missing("Handouts", "XYZ999")
    stack.send("!notes XYZ999")
    stack.send("2")
    assert stack.replies[-1] == replies.materials_missing("Midterm Files", "XYZ999")
    assert stack.adapter.documents == []


def test_the_old_categories_and_commands_are_gone():
    stack = library()
    for command in ("!papers BIO101", "!past_paper BIO101", "!notes_old BIO101"):
        stack.send(command)
    assert stack.replies == [] and stack.adapter.documents == []


def test_a_group_never_receives_another_groups_files():
    stack = ready()
    stack.add_material(["Secret plan."], "Other Group", groups=(GROUP_B,))
    stack.send("!handouts BIO101")
    assert stack.replies[-1] == replies.materials_missing("Handouts", "BIO101")
    stack.send("!notes BIO101")
    stack.send("1")
    assert stack.adapter.documents == []


def test_files_are_sent_from_our_own_storage():
    stack = library()
    stack.send("!handouts BIO101")
    chat, path, name = stack.adapter.documents[-1]
    assert chat == GROUP and name == "Cells Handout.pdf"
    assert Path(path).parent == Path(stack.settings.uploads_dir).resolve()


def test_one_request_sends_at_most_five_files():
    stack = ready()
    for number in range(7):
        stack.add_material([f"Handout number {number}."], f"Handout {number}")
    stack.send("!handouts BIO101")
    assert len(stack.adapter.documents) == 5
    assert stack.replies[-1] == replies.materials_more(2)


def test_one_person_gets_at_most_three_file_requests_a_minute():
    stack = library()
    for _ in range(5):
        stack.send("!handouts BIO101")
    assert len(stack.adapter.documents) == 3
    assert stack.replies[-1] == replies.SLOW_DOWN


def test_a_file_missing_from_disk_or_a_failed_send_gives_a_polite_message():
    stack = ready()
    stack.add_material(["Plants."], "Biology 1")
    for stored in Path(stack.settings.uploads_dir).iterdir():
        stored.unlink()
    stack.send("!handouts BIO101")
    assert stack.replies[-1] == replies.library_failed()

    other = ready()
    other.add_material(["Plants."], "Biology 1")

    def broken(*args, **kwargs):
        raise AdapterError("WhatsApp is not reachable")

    other.adapter.send_document = broken
    other.send("!handouts BIO101")
    assert other.replies[-1] == replies.library_failed()


def test_the_library_is_silent_when_ak_is_off():
    stack = Stack()
    stack.add_material(["Plants."], "Biology 1")
    stack.send("!handouts BIO101")
    stack.send("!notes BIO101")
    stack.send("1")
    assert stack.replies == [] and stack.adapter.documents == []


def test_help_lists_the_new_commands_and_not_the_old_ones():
    text = replies.help_text("AK")
    for command in (
        "!notes",
        "!handouts",
        "!midterm files",
        "!finalterm files",
        "!assignments",
        "!chat on / off",
    ):
        assert command in text
    assert "!papers" not in text and "past papers" not in text


def test_file_names_are_made_safe():
    assert safe_filename("Biology 1") == "Biology 1.pdf"
    assert "/" not in safe_filename("../../etc/passwd") and ".." not in safe_filename(
        "../../etc/passwd"
    )
    assert safe_filename("???") == "file.pdf"
    assert len(safe_filename("x" * 500)) <= 84