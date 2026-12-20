"""Plain-words file requests ("CS101 midterm", "midterm files CS101 MTH101", ...).

These tests only exercise the parser and the helpers around it: no WhatsApp, no database.
The full flow (files, reactions, pagination) is tested in test_library.py.
"""

import pytest

from backend.agent import replies
from backend.materials.categories import (
    MAX_BOOK_CODES_PER_REQUEST,
    MaterialRequest,
    parse_material_request,
)
from backend.materials.drive import DriveFile
from backend.services.drive_library import collect_files

# Book codes are dynamic: none of these is special.
CODES = ["CS101", "MTH202", "eng101", "ACC311", "MGT201", "sta301p", "Ab12"]

FORMS = {
    "midterm": ["{c} midterm", "{c} midterm files", "midterm {c}", "midterm files {c}"],
    "finalterm": ["{c} finalterm", "{c} finalterm files", "finalterm {c}", "finalterm files {c}"],
    "handouts": ["{c} handouts", "handouts {c}"],
}


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("command", sorted(FORMS))
def test_every_command_variation_works_for_any_book_code(command, code):
    for form in FORMS[command]:
        request = parse_material_request(form.format(c=code))
        assert request == MaterialRequest(command, (code.upper(),)), form


@pytest.mark.parametrize(
    ("text", "command"),
    [
        ("CS101 MIDTERM FILES", "midterm"),
        ("  cs101    Midterm   ", "midterm"),
        ("Midterm Files cs101", "midterm"),
        ("CS101 mid-term", "midterm"),
        ("CS101 mid term files", "midterm"),
        ("CS101 midterms", "midterm"),
        ("final term files CS101", "finalterm"),
        ("CS101 final-term", "finalterm"),
        ("CS101 finals", "finalterm"),
        ("CS101 final", "finalterm"),
        ("hand outs CS101", "handouts"),
        ("CS101 handout", "handouts"),
        ("CS101 midterm files.", "midterm"),
        ("midterm CS101!", "midterm"),
    ],
)
def test_letter_case_spacing_and_common_spellings(text, command):
    assert parse_material_request(text) == MaterialRequest(command, ("CS101",))


@pytest.mark.parametrize(
    "text",
    [
        "CS101 MTH101 ENG101 MCM101 midterm files",
        "midterm files CS101 MTH101 ENG101 MCM101",
        "cs101, mth101, eng101, mcm101 midterm files",
        "CS101 and MTH101 and ENG101 and MCM101 midterm files",
        "CS101 aur MTH101 aur ENG101 aur MCM101 midterm files",
        "midterm CS101 & MTH101 & ENG101 & MCM101",
    ],
)
def test_several_books_keep_the_order_they_were_written_in(text):
    assert parse_material_request(text) == MaterialRequest(
        "midterm", ("CS101", "MTH101", "ENG101", "MCM101")
    )


def test_several_books_work_for_finalterm_and_handouts_too():
    assert parse_material_request("CS101 MTH101 finalterm files") == MaterialRequest(
        "finalterm", ("CS101", "MTH101")
    )
    assert parse_material_request("handouts ENG101 MCM101") == MaterialRequest(
        "handouts", ("ENG101", "MCM101")
    )


def test_the_order_is_the_order_asked_not_alphabetical():
    request = parse_material_request("MTH101 CS101 ENG101 handouts")
    assert request.codes == ("MTH101", "CS101", "ENG101")


def test_a_book_named_twice_is_kept_once_in_its_first_place():
    request = parse_material_request("CS101 MTH101 cs101 midterm")
    assert request.codes == ("CS101", "MTH101")


def test_more_books_than_the_limit_are_returned_for_the_caller_to_refuse():
    codes = [f"AB{100 + n}" for n in range(MAX_BOOK_CODES_PER_REQUEST + 1)]
    request = parse_material_request(" ".join(codes) + " midterm")
    assert request is not None and len(request.codes) == MAX_BOOK_CODES_PER_REQUEST + 1


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "   ",
        "midterm",  # no book
        "CS101",  # no category
        "files CS101",
        "midterm files",
        "hello midterm",  # "hello" is not a book code
        "midterm 2024",
        "midterm paper CS101",
        "see you at the midterm",
        "CS101 midterm CS102 midterm",  # two categories
        "CS101 midterm handouts",
        "CS101 midterm MTH101",  # books on both sides of the category
        "!midterm CS101",  # a command: handled by the command path
        "assignments CS101",  # not one of the plain-words categories
        "CS101 midterm " + "x" * 300,
        "A midterm",
        "C101 midterm",  # one letter is not a course code
    ],
)
def test_anything_else_is_not_a_request(text):
    assert parse_material_request(text) is None


def test_a_very_long_list_of_words_is_not_a_request():
    assert parse_material_request("midterm " + " ".join(f"AB{n}" for n in range(100, 130))) is None


# ---- joining the books' files --------------------------------------------------------------
def drive_file(file_id, name):
    return DriveFile(file_id, name)


def test_files_are_joined_in_request_order_and_missing_books_are_reported():
    results = [
        ("CS101", [drive_file("a", "CS101 Notes.pdf"), drive_file("b", "CS101 Chapter 1.pdf")]),
        ("MTH101", [drive_file("c", "MTH101 Book.pdf")]),
        ("ENG101", []),
    ]
    files, owners, missing = collect_files(results)
    assert [f.name for f in files] == ["CS101 Notes.pdf", "CS101 Chapter 1.pdf", "MTH101 Book.pdf"]
    assert owners == ["CS101", "CS101", "MTH101"]
    assert missing == ["ENG101"]


def test_a_file_that_belongs_to_two_requested_books_is_sent_once():
    shared = drive_file("x", "CS101 MTH101 Combined.pdf")
    files, owners, missing = collect_files([("CS101", [shared]), ("MTH101", [shared])])
    assert files == [shared] and owners == ["CS101"] and missing == []


def test_when_nothing_is_found_every_book_is_missing():
    files, owners, missing = collect_files([("CS101", []), ("MTH101", [])])
    assert (files, owners, missing) == ([], [], ["CS101", "MTH101"])


# ---- the messages --------------------------------------------------------------------------
def test_the_overview_separates_the_books_and_says_which_is_unavailable():
    text = replies.materials_overview(
        "Midterm Files",
        [
            ("CS101", ["CS101 Notes.pdf", "CS101 Chapter 1.pdf"]),
            ("MTH101", ["MTH101 Book.pdf"]),
            ("ENG101", []),
        ],
    )
    assert text == (
        "📚 *MIDTERM FILES* · 3 books\n\n"
        "*1. CS101* · 2 files\n• CS101 Notes.pdf\n• CS101 Chapter 1.pdf\n\n"
        "*2. MTH101* · 1 file\n• MTH101 Book.pdf\n\n"
        "*3. ENG101*\n• Not available."
    )


def test_a_long_overview_is_shortened_instead_of_growing_forever():
    rows = [(f"AB{100 + n}", [f"AB{100 + n} Lecture {k}.pdf" for k in range(60)]) for n in range(8)]
    text = replies.materials_overview("Handouts", rows)
    assert len(text) <= replies.OVERVIEW_MAX_CHARS
    assert text.count("*1. AB100*") == 1 and "…and" in text
    assert all(f"AB{100 + n}" in text for n in range(8))  # every book is still named


def test_the_closing_message_lists_the_unavailable_books():
    text = replies.materials_done("923001234567", "CS101, MTH101", "Midterm Files", 3, ["ENG101"])
    assert "*Files shared:* 3" in text and "*Not available:* ENG101" in text
    plain = replies.materials_done("923001234567", "CS101", "Midterm Files", 2)
    assert "Not available" not in plain


def test_the_caption_names_the_book_only_when_several_were_asked_for():
    assert "Book:" not in replies.library_sending("x")
    assert "*Book:* MTH101" in replies.library_sending("x", "MTH101")