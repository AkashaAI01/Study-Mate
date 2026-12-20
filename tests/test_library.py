"""Study-material commands, served straight from (a fake) Google Drive.

Any group where AK is ON can ask for any file: there is no per-group file list.
"""

from pathlib import Path

import pytest

from backend.agent import replies
from backend.core.pending import PendingSelections
from backend.services.drive_library import DriveLibrary
from backend.whatsapp.adapter import AdapterError, Button
from backend.whatsapp.group_handler import safe_filename
from tests.fake_drive import FakeDrive
from tests.helpers import (
    GROUP,
    STUDENT2_LID,
    STUDENT2_PN,
    STUDENT_LID,
    Stack,
    group_info,
)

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
    stack.adapter.reactions.clear()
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


def seven_files(tmp_path) -> Stack:
    drive = FakeDrive(tmp_path)
    for number in range(7):
        drive.add_pdf("handouts", f"hh{number}aaaaaaaaaa", f"CS301 - Part {number}.pdf", [f"p{number}"])
    return make_stack(tmp_path, drive=drive)


def test_one_request_sends_at_most_five_files(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    assert len(stack.adapter.documents) == 5
    assert stack.replies[-1] == replies.materials_progress("CS301", 5, 2)


# ---- sending five at a time, with the More / Stop buttons ---------------------------------
def test_a_batch_is_announced_before_the_files_and_ends_with_two_buttons(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    assert stack.replies[0] == replies.materials_sending(5, 7, "CS301")
    chat, text, buttons = stack.adapter.button_messages[-1]
    assert chat == GROUP and text == replies.materials_progress("CS301", 5, 2)
    assert buttons == [Button("!more", "More 2 Files"), Button("!stop", "Stop")]


def test_the_more_button_sends_the_rest_and_then_no_more_buttons(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    stack.send("!more")  # what a tap on the button arrives as
    assert len(stack.adapter.documents) == 7
    assert replies.materials_sending(2, 2, "CS301") in stack.replies
    assert len(stack.adapter.button_messages) == 1  # nothing left: no new buttons
    assert stack.replies[-1] == replies.materials_done(
        "111222333444555", "CS301", "Handouts", 7
    )
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_expired()
    assert len(stack.adapter.documents) == 7


def test_stop_forgets_the_rest_of_the_list(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    stack.send("!stop")
    assert stack.replies[-1] == replies.materials_stopped(5, 2)
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_expired()
    assert len(stack.adapter.documents) == 5


def test_plain_more_and_stop_only_work_while_a_list_is_waiting(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("more")
    stack.send("stop")
    assert stack.replies == [] and stack.adapter.reactions == []  # just a word in a chat
    stack.send("!handouts CS301")
    stack.send("more")
    assert len(stack.adapter.documents) == 7
    stack.send("!handouts CS301")
    stack.send("STOP")
    assert stack.replies[-1] == replies.materials_stopped(5, 2)


def test_only_the_person_who_asked_can_use_the_buttons(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    as_student2(stack, "!more")
    assert stack.replies[-1] == replies.batch_not_yours()
    as_student2(stack, "!stop")
    assert len(stack.adapter.documents) == 5
    stack.send("!more")  # the person who asked still can
    assert len(stack.adapter.documents) == 7


def test_the_buttons_stop_working_after_three_minutes(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    stack.router._groups._clock = lambda: 10**9
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_expired()
    assert len(stack.adapter.documents) == 5


def test_a_new_request_replaces_the_old_list(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    stack.send("!handouts CS301")
    stack.send("!more")
    assert len(stack.adapter.documents) == 12  # 5 + 5 + the 2 left of the new list
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_expired()


def test_without_buttons_the_same_text_goes_out_plainly(tmp_path):
    stack = seven_files(tmp_path)
    stack.adapter.buttons_enabled = False  # ADAPTER_ALLOW lacks send_buttons
    stack.send("!handouts CS301")
    assert stack.adapter.button_messages == []
    assert stack.replies[-1] == replies.materials_progress("CS301", 5, 2)
    assert "!more" in stack.replies[-1]
    stack.send("!more")  # typing still works
    assert len(stack.adapter.documents) == 7


def test_a_double_tap_never_sends_the_same_files_twice(tmp_path):
    stack = seven_files(tmp_path)
    stack.send("!handouts CS301")
    handler = stack.router._groups
    batch = next(iter(handler._batches.values()))
    batch.busy = True  # the first tap is still being served
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_busy()
    assert len(stack.adapter.documents) == 5


def test_a_file_request_gets_a_check_mark_and_a_missing_book_a_cross(tmp_path):
    stack = with_files(tmp_path)
    found = stack.event("!handouts CS301")
    stack.router.handle_event(found)
    missing = stack.event("!handouts XYZ999")
    stack.router.handle_event(missing)
    assert (GROUP, found.provider_message_id, "✅") in stack.adapter.reactions
    assert (GROUP, missing.provider_message_id, "❌") in stack.adapter.reactions
    assert (GROUP, missing.provider_message_id, "✅") not in stack.adapter.reactions


def test_picking_from_the_notes_menu_also_gets_a_check_mark(tmp_path):
    stack = with_files(tmp_path)
    stack.send("!notes CS301")
    pick = stack.event("1")
    stack.router.handle_event(pick)
    assert (GROUP, pick.provider_message_id, "✅") in stack.adapter.reactions
    assert len(stack.adapter.documents) == 1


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

# ---- the closing "files shared" message and files of every format ---------------------
def twelve_files(tmp_path) -> Stack:
    drive = FakeDrive(tmp_path)
    for number in range(12):
        drive.add_pdf("handouts", f"hh{number:02d}aaaaaaaa", f"CS301 - Part {number:02d}.pdf", [f"p{number}"])
    return make_stack(tmp_path, drive=drive)


def test_a_short_list_ends_with_the_shared_message_and_never_shows_buttons(tmp_path):
    drive = FakeDrive(tmp_path)
    drive.add_pdf("midterm_files", "m1aaaaaaaaaa", "CS301 - Midterm 2023.pdf", ["a"])
    drive.add_pdf("midterm_files", "m2aaaaaaaaaa", "CS301 - Midterm 2024.pdf", ["b"])
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!midterm CS301")
    assert len(stack.adapter.documents) == 2
    assert stack.adapter.button_messages == []
    done = stack.replies[-1]
    assert done == replies.materials_done("111222333444555", "CS301", "Midterm Files", 2)
    assert "Files shared:* 2" in done and "have been shared successfully" in done
    assert stack.adapter.sent_mentions[-1] == [STUDENT_LID]  # the person who asked is tagged


def test_a_long_list_goes_out_in_batches_and_closes_with_the_total(tmp_path):
    stack = twelve_files(tmp_path)
    stack.send("!handouts CS301")
    assert len(stack.adapter.documents) == 5
    assert stack.adapter.button_messages[-1][1] == replies.materials_progress("CS301", 5, 7)
    stack.send("!more")
    assert len(stack.adapter.documents) == 10
    assert stack.adapter.button_messages[-1][1] == replies.materials_progress("CS301", 5, 2)
    assert stack.adapter.button_messages[-1][2][0].text == "More 2 Files"
    stack.send("!more")
    assert len(stack.adapter.documents) == 12
    assert len(stack.adapter.button_messages) == 2  # no buttons after the last batch
    assert stack.replies[-1] == replies.materials_done("111222333444555", "CS301", "Handouts", 12)


def test_exactly_five_files_also_end_with_the_shared_message(tmp_path):
    drive = FakeDrive(tmp_path)
    for number in range(5):
        drive.add_pdf("handouts", f"hh{number}aaaaaaaaaa", f"CS301 - Part {number}.pdf", [f"p{number}"])
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!handouts CS301")
    assert stack.adapter.button_messages == []
    assert stack.replies[-1] == replies.materials_done("111222333444555", "CS301", "Handouts", 5)


def test_a_failed_send_does_not_claim_everything_was_shared(tmp_path):
    stack = with_files(tmp_path)
    stack.adapter.fail = True
    stack.send("!handouts CS301")
    assert all("FILES SHARED" not in text for text in stack.replies)


def test_word_text_and_code_files_are_shared_with_their_own_names(tmp_path):
    drive = FakeDrive(tmp_path)
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Lecture.pdf", ["x"])
    drive.add_other("handouts", "w1aaaaaaaaaa", "CS301 - Notes.docx", b"PK-word")
    drive.add_other("handouts", "t1aaaaaaaaaa", "CS301 - Readme.txt", b"read me")
    drive.add_other("handouts", "c1aaaaaaaaaa", "CS301 - Sorting (C++).cpp", b"int main() {}")
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!handouts CS301")
    assert sent_names(stack) == [  # sorted by name
        "CS301 - Lecture.pdf",
        "CS301 - Notes.docx",
        "CS301 - Readme.txt",
        "CS301 - Sorting (C++).cpp",
    ]
    for _chat, path, name in stack.adapter.documents:
        assert Path(path).suffix == Path(name).suffix  # the stored copy keeps the extension
    assert replies.materials_done("111222333444555", "CS301", "Handouts", 4) == stack.replies[-1]


def test_safe_filename_keeps_the_extension_and_common_name_characters():
    assert safe_filename("Sorting (C++)", ".cpp") == "Sorting (C++).cpp"
    assert safe_filename("Notes", ".docx") == "Notes.docx"
    assert safe_filename("../../etc/passwd", ".txt").endswith(".txt")


# ---- every command searches the whole folder tree of its category ---------------------------
@pytest.mark.parametrize(
    ("command", "category", "label"),
    [
        ("!handouts", "handouts", "Handouts"),
        ("!midterm", "midterm_files", "Midterm Files"),
        ("!finalterm", "final_term_files", "Final Term Files"),
        ("!assignments", "assignments", "Assignments"),
    ],
)
def test_each_command_finds_files_buried_in_nested_folders(tmp_path, command, category, label):
    drive = FakeDrive(tmp_path)
    course = drive.add_folder(category, "nestedCourse0001", "ACC311 - Financial Accounting")
    drive.add_pdf(course, "nestedFileA0001", "Midterm 2023.pdf", ["a"])  # the folder names the course
    fall = drive.add_folder(course, "nestedFall00001", "Fall 2024")
    archive = drive.add_folder(fall, "nestedArchive001", "Archive")
    drive.add_pdf(archive, "nestedFileB0001", "Past Paper.pdf", ["b"])
    drive.add_pdf(category, "nestedFileC0001", "ACC311 - Direct.pdf", ["c"])
    drive.add_pdf(category, "nestedFileD0001", "ACC312 - Other course.pdf", ["d"])  # not ACC311
    other = drive.add_folder(category, "nestedOther0001", "ACC312 - Other")
    drive.add_pdf(other, "nestedFileE0001", "Notes.pdf", ["e"])  # not ACC311 either
    stack = make_stack(tmp_path, drive=drive)
    stack.send(f"{command} ACC311")
    assert sent_names(stack) == ["ACC311 - Direct.pdf", "Midterm 2023.pdf", "Past Paper.pdf"]
    assert stack.replies[-1] == replies.materials_done("111222333444555", "ACC311", label, 3)
    assert [r[2] for r in stack.adapter.reactions] == ["✅"]  # the request got its check mark


def test_nested_files_are_sent_five_at_a_time_like_any_others(tmp_path):
    drive = FakeDrive(tmp_path)
    course = drive.add_folder("midterm_files", "batchCourse0001", "ACC311")
    folder = course
    for number in range(8):  # eight files, each one folder deeper
        folder = drive.add_folder(folder, f"batchLevel{number:05d}", f"Level {number}")
        drive.add_pdf(folder, f"batchFile{number:06d}", f"Paper {number}.pdf", [f"p{number}"])
    stack = make_stack(tmp_path, drive=drive)
    stack.send("!midterm ACC311")
    assert len(stack.adapter.documents) == 5
    assert stack.replies[0] == replies.materials_sending(5, 8, "ACC311")
    stack.send("!more")
    assert len(stack.adapter.documents) == 8


# ---- plain-words requests, several books at once, 3-minute sessions -------------------------
def files_for_books(tmp_path, category="midterm_files", books=None) -> Stack:
    """A Drive with the given {book code: [file names]} in one category."""
    books = books if books is not None else {
        "CS101": ["CS101 Chapter 1.pdf", "CS101 Notes.pdf"],
        "MTH101": ["MTH101 Book.pdf"],
    }
    drive = FakeDrive(tmp_path)
    number = 0
    for code, names in books.items():
        for name in names:
            number += 1
            drive.add_pdf(category, f"book{number:08d}", name, [f"{code}-{number}"])
    return make_stack(tmp_path, drive=drive)


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("CS301 midterm", "Midterm Files"),
        ("CS301 midterm files", "Midterm Files"),
        ("midterm CS301", "Midterm Files"),
        ("midterm files CS301", "Midterm Files"),
        ("CS301 finalterm", "Final Term Files"),
        ("CS301 finalterm files", "Final Term Files"),
        ("finalterm CS301", "Final Term Files"),
        ("finalterm files CS301", "Final Term Files"),
        ("CS301 handouts", "Handouts"),
        ("handouts CS301", "Handouts"),
        ("cs301 MID TERM FILES", "Midterm Files"),
    ],
)
def test_the_short_plain_forms_work_without_an_exclamation_mark(tmp_path, text, label):
    stack = with_files(tmp_path)
    event = stack.event(text)
    stack.router.handle_event(event)
    assert len(stack.adapter.documents) == 1
    assert stack.replies[-1] == replies.materials_done("111222333444555", "CS301", label, 1)
    assert stack.adapter.reactions == [(GROUP, event.provider_message_id, "✅")]


def test_admins_and_members_can_both_use_the_plain_forms(tmp_path):
    stack = with_files(tmp_path)
    stack.as_admin("CS301 handouts")
    stack.send("midterm CS301")
    assert len(stack.adapter.documents) == 2


def test_ordinary_chat_never_starts_a_file_search(tmp_path):
    stack = with_files(tmp_path)
    for text in ("hello everyone", "midterm", "CS301", "hello midterm", "midterm 2024", "see you at the midterm"):
        stack.send(text)
    assert stack.adapter.documents == [] and stack.replies == [] and stack.adapter.reactions == []


def test_plain_requests_stay_silent_in_a_group_where_ak_is_off(tmp_path):
    stack = with_files(tmp_path)
    stack.as_owner("!ak off")
    stack.adapter.sent.clear()
    stack.adapter.reactions.clear()
    stack.send("CS301 midterm")
    assert stack.adapter.documents == [] and stack.replies == [] and stack.adapter.reactions == []


def test_several_books_are_listed_in_order_and_an_unavailable_one_is_reported(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("CS101 MTH101 ENG101 midterm files")
    overview = replies.materials_overview(
        "Midterm Files",
        [
            ("CS101", ["CS101 Chapter 1.pdf", "CS101 Notes.pdf"]),
            ("MTH101", ["MTH101 Book.pdf"]),
            ("ENG101", []),
        ],
    )
    assert stack.replies[0] == overview
    assert overview.index("CS101") < overview.index("MTH101") < overview.index("ENG101")
    assert "ENG101*\n• Not available." in overview
    assert stack.replies[1] == replies.materials_sending(3, 3, "CS101, MTH101")
    assert sent_names(stack) == ["CS101 Chapter 1.pdf", "CS101 Notes.pdf", "MTH101 Book.pdf"]
    assert stack.replies[-1] == replies.materials_done(
        "111222333444555", "CS101, MTH101", "Midterm Files", 3, ["ENG101"]
    )
    assert "Not available:* ENG101" in stack.replies[-1]
    assert stack.adapter.reactions[-1][2] == "✅"


def test_the_order_the_books_were_asked_in_is_kept(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("midterm MTH101 CS101")
    assert sent_names(stack) == ["MTH101 Book.pdf", "CS101 Chapter 1.pdf", "CS101 Notes.pdf"]
    assert stack.replies[0].index("1. MTH101") < stack.replies[0].index("2. CS101")


def test_every_book_unavailable_says_so_for_each_and_gets_a_cross(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("ENG101 MCM101 midterm")
    assert stack.adapter.documents == []
    assert stack.replies == [replies.materials_overview("Midterm Files", [("ENG101", []), ("MCM101", [])])]
    assert stack.replies[0].count("Not available.") == 2
    assert stack.adapter.reactions[-1][2] == "❌"


def test_a_single_unavailable_book_keeps_its_own_message(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("ENG101 midterm")
    assert stack.replies == [replies.materials_missing("Midterm Files", "ENG101")]


def test_the_same_book_twice_is_searched_once(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("CS101 cs101 MTH101 midterm")
    assert sent_names(stack) == ["CS101 Chapter 1.pdf", "CS101 Notes.pdf", "MTH101 Book.pdf"]


def test_finalterm_and_handouts_work_with_several_books_too(tmp_path):
    for text, category in (("CS101 MTH101 finalterm files", "final_term_files"), ("handouts CS101 MTH101", "handouts")):
        folder = tmp_path / category
        folder.mkdir()
        stack = files_for_books(folder, category)
        stack.send(text)
        assert sent_names(stack) == ["CS101 Chapter 1.pdf", "CS101 Notes.pdf", "MTH101 Book.pdf"]


def test_the_commands_with_an_exclamation_mark_take_several_books_too(tmp_path):
    stack = files_for_books(tmp_path)
    stack.send("!midterm files CS101 MTH101")
    assert len(stack.adapter.documents) == 3
    assert stack.replies[0].startswith("📚 *MIDTERM FILES*")


def test_too_many_books_in_one_message_is_refused_not_trimmed(tmp_path):
    stack = files_for_books(tmp_path)
    codes = " ".join(f"AB{100 + n}" for n in range(9))
    stack.send(f"{codes} midterm")
    assert stack.replies == [replies.too_many_books(8)]
    assert stack.adapter.documents == []
    assert stack.adapter.reactions[-1][2] == "❌"


def test_files_of_several_books_are_sent_five_at_a_time_across_books(tmp_path):
    books = {"CS101": [f"CS101 Part {n}.pdf" for n in range(1, 5)], "MTH101": [f"MTH101 Part {n}.pdf" for n in range(1, 5)]}
    stack = files_for_books(tmp_path, books=books)
    stack.send("CS101 MTH101 midterm")
    assert stack.replies[1] == replies.materials_sending(5, 8, "CS101, MTH101")
    assert len(stack.adapter.documents) == 5
    assert stack.adapter.button_messages[-1][1] == replies.materials_progress("CS101, MTH101", 5, 3)
    stack.send("!more")
    assert len(stack.adapter.documents) == 8
    assert stack.replies[-1] == replies.materials_done("111222333444555", "CS101, MTH101", "Midterm Files", 8)
    assert sent_names(stack)[:4] == [f"CS101 Part {n}.pdf" for n in range(1, 5)]
    assert sent_names(stack)[4:] == [f"MTH101 Part {n}.pdf" for n in range(1, 5)]


def test_a_second_request_cannot_overlap_files_still_being_sent(tmp_path):
    stack = with_files(tmp_path)
    handler = stack.router._groups
    event = stack.event("CS301 midterm")
    handler._sending.add((GROUP, handler._actor(event)))  # their first list is still going out
    stack.router.handle_event(event)
    assert stack.replies[-1] == replies.batch_busy()
    assert stack.adapter.documents == []
    handler._sending.clear()
    stack.send("CS301 midterm")  # once it has finished, a new request works again
    assert len(stack.adapter.documents) == 1


def test_a_list_waits_for_three_minutes_not_longer(tmp_path):
    stack = seven_files(tmp_path)
    handler = stack.router._groups
    handler._clock = lambda: 1000.0
    stack.send("CS301 handouts")
    handler._clock = lambda: 1000.0 + 179
    stack.send("!more")
    assert len(stack.adapter.documents) == 7
    stack.send("CS301 handouts")
    handler._clock = lambda: 2000.0 + 181
    stack.send("!more")
    assert stack.replies[-1] == replies.batch_expired()
    assert len(stack.adapter.documents) == 12