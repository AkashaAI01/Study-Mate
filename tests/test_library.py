from pathlib import Path

from backend.agent import replies
from backend.whatsapp.adapter import AdapterError
from backend.whatsapp.group_handler import safe_filename
from tests.helpers import GROUP, Stack

GROUP_B = "120363000000000002@g.us"


def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    return stack


def test_an_empty_library_says_so_for_each_kind():
    stack = ready()
    for command in ("notes", "assignment", "papers"):
        stack.send(f"!{command}")
    assert stack.replies == [
        replies.library_empty(c) for c in ("notes", "assignment", "papers")
    ]


def test_the_list_is_numbered_and_only_shows_the_asked_kind():
    stack = ready()
    stack.add_material(["Photosynthesis text."], title="Biology 1")
    stack.add_material(["Mughal empire text."], title="History 1")
    stack.add_material(
        ["Sheet one questions."], title="Sheet 1", material_type="assignment"
    )
    stack.add_material(
        ["Final 2024 paper."], title="Final 2024", material_type="past_paper"
    )
    stack.send("!notes")
    listing = stack.replies[-1]
    assert "1. Biology 1 · BIO · 1 pages" in listing and "2. History 1" in listing
    assert "Sheet 1" not in listing and "Final 2024" not in listing
    stack.send("!assignment")
    assert "1. Sheet 1" in stack.replies[-1]
    stack.send("!papers")
    assert "1. Final 2024" in stack.replies[-1]


def test_a_number_sends_that_file_from_our_own_storage():
    stack = ready()
    stack.add_material(["Photosynthesis text."], title="Biology 1")
    stack.add_material(["Mughal empire text."], title="History 1")
    stack.send("!notes 2")
    chat, path, name = stack.adapter.documents[-1]
    assert chat == GROUP and name == "History 1.pdf"
    assert (
        Path(path).is_file()
        and Path(path).parent == Path(stack.settings.uploads_dir).resolve()
    )


def test_words_find_a_file_and_several_matches_are_listed_instead():
    stack = ready()
    stack.add_material(["Plants."], title="Biology Lecture 1")
    stack.add_material(["Cells."], title="Biology Lecture 2")
    stack.add_material(["Empire."], title="History Lecture 1")
    stack.send("!notes history")
    assert [d[2] for d in stack.adapter.documents] == ["History Lecture 1.pdf"]
    stack.send("!notes biology")
    assert len(stack.adapter.documents) == 1  # two matches: nothing sent
    assert (
        "Be more specific" in stack.replies[-1]
        and "Biology Lecture 2" in stack.replies[-1]
    )
    stack.send("!notes lecture 2")
    assert stack.adapter.documents[-1][2] == "Biology Lecture 2.pdf"


def test_no_match_and_numbers_out_of_range_are_explained():
    stack = ready()
    stack.add_material(["Plants."], title="Biology 1")
    stack.send("!notes physics")
    stack.send("!notes 7")
    stack.send("!notes 0")
    assert stack.replies[-3:] == [replies.library_no_match("notes")] * 3
    assert stack.adapter.documents == []


def test_a_group_never_sees_or_receives_another_groups_files():
    stack = ready()
    stack.add_material(["Secret plan."], title="Other Group Notes", groups=(GROUP_B,))
    stack.send("!notes")
    assert stack.replies[-1] == replies.library_empty("notes")
    stack.send("!notes other")
    assert stack.adapter.documents == []


def test_one_person_gets_at_most_three_files_a_minute():
    stack = ready()
    stack.add_material(["Plants."], title="Biology 1")
    for _ in range(5):
        stack.send("!notes 1")
    assert len(stack.adapter.documents) == 3
    assert stack.replies[-1] == replies.SLOW_DOWN


def test_a_file_missing_from_disk_or_a_failed_send_gives_a_polite_message():
    stack = ready()
    stack.add_material(["Plants."], title="Biology 1")
    for stored in Path(stack.settings.uploads_dir).iterdir():
        stored.unlink()
    stack.send("!notes 1")
    assert stack.replies[-1] == replies.library_failed()

    other = ready()
    other.add_material(["Plants."], title="Biology 1")

    def broken(*args, **kwargs):
        raise AdapterError("WhatsApp is not reachable")

    other.adapter.send_document = broken
    other.send("!notes 1")
    assert other.replies[-1] == replies.library_failed()


def test_file_names_are_made_safe():
    assert safe_filename("Biology 1") == "Biology 1.pdf"
    assert "/" not in safe_filename("../../etc/passwd") and ".." not in safe_filename(
        "../../etc/passwd"
    )
    assert safe_filename("???") == "file.pdf"
    assert len(safe_filename("x" * 500)) <= 84


def test_the_library_is_silent_when_ak_is_off():
    stack = Stack()
    stack.add_material(["Plants."], title="Biology 1")
    stack.send("!notes")
    assert stack.replies == [] and stack.adapter.documents == []


def test_the_hint_matches_how_many_files_there_are():
    stack = ready()
    stack.add_material(["Plants."], title="Biology 1")
    stack.send("!notes")
    assert "!notes 1* to get file number 1" in stack.replies[-1]
    stack.add_material(["Cells."], title="Biology 2")
    stack.send("!notes")
    assert "!notes 2* to get file number 2" in stack.replies[-1]