"""Study-material commands, served straight from (a fake) Google Drive.

Any group where AK is ON can ask for any file: there is no per-group file list.
"""

from pathlib import Path

from backend.agent import replies
from backend.core.pending import PendingSelections
from backend.services.drive_library import DriveLibrary
from backend.whatsapp.adapter import AdapterError
from backend.whatsapp.group_handler import safe_filename
from tests.fake_drive import FakeDrive
from tests.helpers import GROUP, STUDENT2_LID, STUDENT2_PN, Stack, group_info

GROUP_B = "120363000000000002@g.us"


def make_stack(tmp_path, connected: bool = True, drive: FakeDrive | None = None) -> Stack:
    """A stack whose router is connected to a fake Drive (or to none)."""
    drive = drive or FakeDrive(tmp_path)
    stack = Stack()
    stack.fake_drive = drive
    if connected:
        library = DriveLibrary(
            drive.client(), Path(stack.settings.uploads_dir), 1_000_000, 60
        )
        stack.router._groups._drive = library
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    return stack


def with_files(tmp_path) -> Stack:
    """One CS301 file in each of the four Drive folders."""
    drive = FakeDrive(tmp_path)
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Lecture 1.pdf", ["Cells are alive."])
    drive.add_pdf("midterm_files", "m1aaaaaaaaaa", "CS301 - Midterm 2024.pdf", ["Midterm."])
    drive.add_pdf("final_term_files", "f1aaaaaaaaaa", "CS301_Final 2024.pdf", ["Final."])
    drive.add_pdf("assignments", "a1aaaaaaaaaa", "CS301 - Assignment 1.pdf", ["Solve."])
    return make_stack(tmp_path, drive=drive)


def sent_names(stack: Stack) -> list[str]:
    return [d[2] for d in stack.adapter.documents]


def as_student2(stack: Stack, text: str, **extra) -> None:
    stack.send(
        text,
        sender_id=STUDENT2_PN,
        sender_alt_id=STUDENT2_LID,
        raw_participant=STUDENT2_LID,
        **extra,
    )


# ---- the !notes menu -------------------------------------------------------
def test_notes_shows_the_study_material_menu(tmp_path):
    stack = make_stack(tmp_path)
    stack.send("!notes CS301")
    menu = stack.replies[-1]
    assert "Study Material Menu" in menu and "CS301" in menu
    assert "1. Handouts" in menu and "2. Midterm Files" in menu
    assert "3. Final Term Files" in menu
    assert "Assignments" not in menu
    assert stack.fake_drive.requests == []  # showing the menu needs no Drive call


def test_notes_needs_a_valid_book_code(tmp_path):
    stack = make_stack(tmp_path)
    stack.send("!notes")
    stack.send("!notes ???")
    stack.send("!notes cs 301")
    assert stack.replies == [
        replies.notes_usage(),
        replies.invalid_book_code(),
        replies.notes_usage(),
    ]


def test_replies_1_2_3_pick_the_matching_category(tmp_path):
    for choice, expected in (
        ("1", "CS301 - Lecture 1.pdf"),
        ("2", "CS301 - Midterm 2024.pdf"),
        ("3", "CS301_Final 2024.pdf"),
    ):
        stack = with_files(tmp_path / choice)
        stack.send("!notes CS301")
        stack.send(choice)
        assert sent_names(stack) == [expected]


def test_the_menu_belongs_to_the_person_who_asked(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!notes CS301")  # the first student asks
    as_student2(stack, "1")  # somebody else answers: nothing happens
    assert stack.adapter.documents == []
    stack.send("1")  # the asker answers
    assert sent_names(stack) == ["CS301 - Lecture 1.pdf"]


def test_a_choice_works_only_once_and_needs_a_menu(tmp_path):
    stack = with_files(tmp_path)
    stack.send("1")  # no menu was shown
    assert stack.adapter.documents == []
    stack.send("!notes CS301")
    stack.send("1")
    stack.send("1")  # the menu was already used
    assert len(stack.adapter.documents) == 1


def test_other_numbers_do_not_pick_anything(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!notes CS301")
    stack.send("4")
    stack.send("one")
    assert stack.adapter.documents == []


def test_an_old_menu_expires(tmp_path):
    stack = with_files(tmp_path)
    now = [1000.0]
    stack.router._groups._pending = PendingSelections(120, clock=lambda: now[0])
    stack.send("!notes CS301")
    now[0] += 121  # two minutes later the menu is stale
    stack.send("1")
    assert stack.adapter.documents == []
    stack.send("!notes CS301")
    now[0] += 60  # still fresh
    stack.send("1")
    assert sent_names(stack) == ["CS301 - Lecture 1.pdf"]


def test_pending_selections_are_per_group_and_per_user_and_expire():
    now = [0.0]
    pending = PendingSelections(120, clock=lambda: now[0])
    pending.set(GROUP, "alice", "CS301")
    assert pending.take(GROUP_B, "alice") is None
    assert pending.take(GROUP, "bob") is None
    assert pending.has(GROUP, "alice")
    assert pending.take(GROUP, "alice") == "CS301"
    assert pending.take(GROUP, "alice") is None
    pending.set(GROUP, "alice", "CS301")
    now[0] = 120
    assert pending.take(GROUP, "alice") is None


# ---- direct commands -------------------------------------------------------
def test_each_direct_command_searches_only_its_own_folder(tmp_path):
    cases = {
        "!handouts CS301": "CS301 - Lecture 1.pdf",
        "!midterm files CS301": "CS301 - Midterm 2024.pdf",
        "!midterm CS301": "CS301 - Midterm 2024.pdf",
        "!finalterm files CS301": "CS301_Final 2024.pdf",
        "!assignments CS301": "CS301 - Assignment 1.pdf",
        "!assignment CS301": "CS301 - Assignment 1.pdf",  # old singular spelling
        "!handouts cs301": "CS301 - Lecture 1.pdf",  # the code is not case sensitive
    }
    for number, (command, expected) in enumerate(cases.items()):
        stack = with_files(tmp_path / str(number))
        stack.send(command)
        assert sent_names(stack) == [expected], command


def test_direct_commands_without_a_code_explain_how_to_write_them(tmp_path):
    stack = make_stack(tmp_path)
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
    assert stack.adapter.documents == [] and stack.fake_drive.requests == []


def test_only_files_starting_with_the_book_code_are_sent(tmp_path):
    drive = FakeDrive(tmp_path)
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Cells.pdf", ["cells"])
    drive.add_pdf("handouts", "h2aaaaaaaaaa", "CS3010 - Other.pdf", ["other"])
    drive.add_pdf("handouts", "h3aaaaaaaaaa", "CS302 - Atoms.pdf", ["atoms"])
    drive.add_pdf("handouts", "h4aaaaaaaaaa", "Notes about CS301.pdf", ["loose"])
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!handouts CS301")
    assert sent_names(stack) == ["CS301 - Cells.pdf"]


def test_missing_materials_get_a_helpful_answer(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!handouts XYZ999")
    assert stack.replies[-1] == replies.materials_missing("Handouts", "XYZ999")
    stack.send("!notes XYZ999")
    stack.send("2")
    assert stack.replies[-1] == replies.materials_missing("Midterm Files", "XYZ999")
    assert stack.adapter.documents == []


def test_the_old_categories_and_commands_are_gone(tmp_path):
    stack = with_files(tmp_path)
    for command in ("!papers CS301", "!past_paper CS301", "!notes_old CS301"):
        stack.send(command)
    assert stack.replies == [] and stack.adapter.documents == []


# ---- any group may ask (no "add to group" step any more) -------------------------------
def test_every_group_with_ak_on_gets_the_same_drive_files(tmp_path):
    stack = with_files(tmp_path)
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.adapter.sent.clear()
    stack.send("!handouts CS301", chat_id=GROUP_B)
    stack.send("!handouts CS301")
    assert [d[0] for d in stack.adapter.documents] == [GROUP_B, GROUP]
    assert sent_names(stack) == ["CS301 - Lecture 1.pdf"] * 2


def test_a_group_where_ak_is_off_gets_nothing(tmp_path):
    drive = FakeDrive(tmp_path)
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Lecture 1.pdf", ["x"])
    stack = make_stack(tmp_path, drive=drive)
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}  # AK never switched on
    stack.send("!handouts CS301", chat_id=GROUP_B)
    stack.send("!notes CS301", chat_id=GROUP_B)
    stack.send("1", chat_id=GROUP_B)
    assert stack.adapter.documents == [] and stack.replies == []


def test_the_library_is_silent_when_ak_is_off(tmp_path):
    stack = Stack()
    stack.router._groups._drive = DriveLibrary(
        FakeDrive(tmp_path).client(), Path(stack.settings.uploads_dir), 1_000_000, 60
    )
    stack.send("!handouts CS301")
    stack.send("!notes CS301")
    stack.send("1")
    assert stack.replies == [] and stack.adapter.documents == []


# ---- sending, caching and failures ---------------------------------------------------------
def test_files_are_sent_from_our_own_storage_under_their_drive_name(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!handouts CS301")
    chat, path, name = stack.adapter.documents[-1]
    assert chat == GROUP and name == "CS301 - Lecture 1.pdf"
    assert Path(path).parent == Path(stack.settings.uploads_dir).resolve()
    assert Path(path).read_bytes().startswith(b"%PDF-")


def test_a_second_request_reuses_the_downloaded_copy(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!handouts CS301")
    as_student2(stack, "!handouts CS301")
    assert len(stack.adapter.documents) == 2
    assert stack.fake_drive.download_calls == 1 and stack.fake_drive.list_calls == 1


def test_one_request_sends_at_most_five_files(tmp_path):
    drive = FakeDrive(tmp_path)
    for number in range(7):
        drive.add_pdf("handouts", f"hh{number}aaaaaaaaaa", f"CS301 - Part {number}.pdf", [f"p{number}"])
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!handouts CS301")
    assert len(stack.adapter.documents) == 5
    assert stack.replies[-1] == replies.materials_more(2)


def test_one_person_gets_at_most_three_file_requests_a_minute(tmp_path):
    stack = with_files(tmp_path)
    for _ in range(5):
        stack.send("!handouts CS301")
    assert len(stack.adapter.documents) == 3
    assert stack.replies[-1] == replies.SLOW_DOWN


def test_when_drive_is_not_connected_people_are_told(tmp_path):
    stack = make_stack(tmp_path, connected=False)
    stack.send("!handouts CS301")
    stack.send("!notes CS301")
    stack.send("1")
    assert stack.replies[0] == replies.drive_not_connected()
    assert stack.replies[-1] == replies.drive_not_connected()
    assert stack.adapter.documents == []


def test_a_drive_outage_gives_a_polite_message(tmp_path):
    stack = with_files(tmp_path)
    stack.fake_drive.status = 500
    stack.send("!handouts CS301")
    assert stack.replies[-1] == replies.drive_unavailable()
    stack.fake_drive.status = None  # and it recovers by itself
    stack.router._groups._drive._listings.clear()
    stack.send("!midterm files CS301")
    assert sent_names(stack) == ["CS301 - Midterm 2024.pdf"]


def test_a_broken_drive_file_or_a_failed_send_gives_a_polite_message(tmp_path):
    drive = FakeDrive(tmp_path)
    drive.add("handouts", "fake1aaaaaaa", "CS301 - fake.pdf", b"<html>not a pdf</html>")
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!handouts CS301")
    assert stack.replies[-1] == replies.library_failed()
    assert stack.adapter.documents == []

    other = with_files(tmp_path / "other")

    def broken(*args, **kwargs):
        raise AdapterError("WhatsApp is not reachable")

    other.adapter.send_document = broken
    other.send("!handouts CS301")
    assert other.replies[-1] == replies.library_failed()


def test_help_lists_the_new_commands_and_not_the_old_ones():
    text = replies.help_text("AK")
    for command in ("!notes", "!handouts", "!midterm files", "!finalterm files", "!assignments", "!chat on / off"):
        assert command in text
    assert "!papers" not in text and "past papers" not in text


def test_file_names_are_made_safe():
    assert safe_filename("Biology 1") == "Biology 1.pdf"
    assert safe_filename("CS301 - Lecture 1") == "CS301 - Lecture 1.pdf"
    assert "/" not in safe_filename("../../etc/passwd") and ".." not in safe_filename("../../etc/passwd")
    assert safe_filename("???") == "file.pdf"
    assert len(safe_filename("x" * 500)) <= 84