"""Searching the WHOLE folder tree of a category in Google Drive (against a FAKE Drive).

A request like `!midterm ACC311` must find the book's files wherever they are under the
configured folder: directly inside it, inside a course folder, or buried many folders
deep; for all four categories, and never outside the category's own folder.
"""

import math
import re

import pytest

from backend.materials.drive import FOLDER_ID_PATTERN, DriveClient, DriveError
from backend.services.drive_library import DriveLibrary
from tests.fake_drive import FOLDERS, ROOT_ID, SECRET, FakeDrive

CATEGORIES = ["handouts", "midterm_files", "final_term_files", "assignments"]
KEYS = {"handouts": "hh", "midterm_files": "mm", "final_term_files": "ff", "assignments": "aa"}


@pytest.fixture
def drive(tmp_path):
    return FakeDrive(tmp_path)


def make_library(drive, tmp_path, client=None, now=None):
    now = now if now is not None else [0.0]
    return DriveLibrary(
        client or drive.client(), tmp_path / "uploads", 1_000_000, 60, clock=lambda: now[0]
    )


def names(files):
    return sorted(f.name for f in files)


def course_tree(drive, category):
    """A realistic category folder: ACC311 files at several depths, plus look-alikes that
    must NOT be returned for ACC311."""
    k = KEYS[category]
    def body(label):
        return f"{k}-{label}".encode()  # a different content for every file
    # directly inside the category folder
    drive.add(category, f"{k}direct0000001", "ACC311 - Direct.pdf", body("direct"))
    drive.add(category, f"{k}otherCourse001", "ACC312 - Other course.pdf", body("312"))
    drive.add(category, f"{k}lookalike0001x", "ACC3110 - Lookalike.pdf", body("3110"))
    # a course folder: files inside need not repeat the code in their own names
    course = drive.add_folder(category, f"{k}courseAcc31101", "ACC311 - Financial Accounting")
    drive.add(course, f"{k}courseFile0001", "Midterm 2023.pdf", body("midterm"))
    term = drive.add_folder(course, f"{k}termFall202401", "Fall 2024")
    drive.add(term, f"{k}termFile000001", "Past paper.docx", body("paper"))
    # six folders further down
    deep = course
    for level in range(1, 7):
        deep = drive.add_folder(deep, f"{k}deepLevel{level:02d}00", f"Level {level}")
    drive.add(deep, f"{k}deepFile000001", "Buried.txt", body("buried"))
    # other courses' folders, including one whose name only STARTS like ACC311
    other = drive.add_folder(category, f"{k}courseAcc31201", "ACC312 - Other")
    drive.add(other, f"{k}otherFile000001", "Notes.pdf", body("other-notes"))
    lookalike = drive.add_folder(category, f"{k}courseAcc311001", "ACC3110 Lookalike")
    drive.add(lookalike, f"{k}lookFile000001", "Notes.pdf", body("look-notes"))
    # a folder of no particular course: only a file that names the code is ours
    misc = drive.add_folder(category, f"{k}miscFolder0001", "Misc")
    drive.add(misc, f"{k}miscByName0001", "ACC311 - Buried by name.pdf", body("misc"))
    drive.add(misc, f"{k}miscUnrelated01", "Unrelated.pdf", body("unrelated"))
    drive.add_folder(category, f"{k}emptyFolder001", "Empty")  # an empty folder


EXPECTED_ACC311 = [
    "ACC311 - Buried by name.pdf",
    "ACC311 - Direct.pdf",
    "Buried.txt",
    "Midterm 2023.pdf",
    "Past paper.docx",
]


# ---- all four categories, nested at several depths --------------------------------------
@pytest.mark.parametrize("category", CATEGORIES)
def test_each_category_finds_direct_nested_and_deeply_nested_files(drive, tmp_path, category):
    course_tree(drive, category)
    library = make_library(drive, tmp_path)
    assert names(library.find(category, "ACC311")) == EXPECTED_ACC311
    # other codes get only their own files, and "ACC3110" is not "ACC311"
    assert names(library.find(category, "ACC312")) == ["ACC312 - Other course.pdf", "Notes.pdf"]
    assert names(library.find(category, "ACC3110")) == ["ACC3110 - Lookalike.pdf", "Notes.pdf"]
    assert library.find(category, "ZZZ999") == []


@pytest.mark.parametrize("category", CATEGORIES)
def test_directly_given_folder_ids_search_the_tree_without_any_name_lookup(
    drive, tmp_path, category
):
    course_tree(drive, category)
    library = make_library(drive, tmp_path, drive.client(FOLDERS, root=""))
    assert names(library.find(category, "ACC311")) == EXPECTED_ACC311
    assert not any("application/vnd.google-apps.folder" in q for q in drive.queries)


def test_all_four_categories_stay_inside_their_own_folder(drive, tmp_path):
    for category in CATEGORIES:
        course_tree(drive, category)
    client = drive.client()
    library = make_library(drive, tmp_path, client)
    for category in CATEGORIES:
        found = library.find(category, "ACC311")
        assert names(found) == EXPECTED_ACC311
        prefix = KEYS[category]
        assert all(f.id.startswith(prefix) for f in found)  # nothing from another category


def test_a_folder_that_is_not_under_the_category_folder_is_never_searched(drive, tmp_path):
    course_tree(drive, "midterm_files")
    # a folder next to the category folders, and one more inside a DIFFERENT category
    outside = drive.add_folder(ROOT_ID, "outsideFolder0001", "ACC311 - outside")
    drive.add(outside, "outsideFile00001", "ACC311 - Not mine.pdf", b"outside")
    drive.add("handouts", "handoutsFile0001", "ACC311 - Handout.pdf", b"handout")
    library = make_library(drive, tmp_path)
    assert names(library.find("midterm_files", "ACC311")) == EXPECTED_ACC311
    assert names(library.find("handouts", "ACC311")) == ["ACC311 - Handout.pdf"]


def test_files_know_the_folders_they_sit_in(drive):
    course_tree(drive, "midterm_files")
    by_name = {f.name: f for f in drive.client().list_files("midterm_files")}
    assert by_name["ACC311 - Direct.pdf"].folders == ()
    assert by_name["Midterm 2023.pdf"].folders == ("ACC311 - Financial Accounting",)
    assert by_name["Past paper.docx"].folders == ("ACC311 - Financial Accounting", "Fall 2024")
    assert by_name["Buried.txt"].folders[-1] == "Level 6" and len(by_name["Buried.txt"].folders) == 7


def test_the_pdf_only_search_also_reaches_nested_pdfs(drive, tmp_path):
    course_tree(drive, "handouts")
    library = make_library(drive, tmp_path)
    found = library.find("handouts", "ACC311", pdf_only=True)
    assert names(found) == ["ACC311 - Buried by name.pdf", "ACC311 - Direct.pdf", "Midterm 2023.pdf"]


# ---- depth is unlimited ----------------------------------------------------------------------
def test_there_is_no_limit_to_how_deep_folders_go(drive):
    folder = "midterm_files"
    for level in range(40):
        folder = drive.add_folder(folder, f"chainLevel{level:04d}", f"Level {level}")
    drive.add(folder, "chainBottomFile1", "ACC311 - Bottom.pdf", b"bottom")
    assert [f.name for f in drive.client().list_files("midterm_files")] == ["ACC311 - Bottom.pdf"]
    assert drive.list_calls == 41  # the category folder plus one request per level


# ---- duplicates ---------------------------------------------------------------------------------
def test_the_same_file_in_several_places_is_listed_once(drive):
    shared = drive.add_folder("handouts", "sharedFolder0001", "Shared")
    drive.add(shared, "sharedFile00001", "ACC311 - Shared.pdf", b"shared")
    other = drive.add_folder("handouts", "otherFolder00001", "Other")
    drive.link_folder(other, shared)  # the same folder (same ID) also appears inside "Other"
    assert [f.name for f in drive.client().list_files("handouts")] == ["ACC311 - Shared.pdf"]


def test_a_copy_with_the_same_content_is_listed_once(drive):
    drive.checksums = True
    drive.add("handouts", "original000001", "ACC311 - Lecture.pdf", b"same bytes")
    folder = drive.add_folder("handouts", "archiveFolder001", "Archive")
    drive.add(folder, "copyOfOriginal01", "ACC311 - Lecture (copy).pdf", b"same bytes")
    drive.add(folder, "differentFile001", "ACC311 - Other.pdf", b"other bytes")
    found = drive.client().list_files("handouts")
    assert names(found) == ["ACC311 - Lecture.pdf", "ACC311 - Other.pdf"]


def test_files_with_the_same_name_but_different_content_are_both_kept(drive):
    drive.checksums = True
    first = drive.add_folder("handouts", "fallFolder00001", "Fall")
    second = drive.add_folder("handouts", "springFolder001", "Spring")
    drive.add(first, "fallNotes000001", "ACC311 - Notes.pdf", b"fall")
    drive.add(second, "springNotes0001", "ACC311 - Notes.pdf", b"spring")
    assert len(drive.client().list_files("handouts")) == 2


def test_a_folder_that_contains_itself_does_not_loop_forever(drive):
    course = drive.add_folder("handouts", "courseFolder0001", "ACC311")
    child = drive.add_folder(course, "childFolder00001", "Child")
    drive.add(child, "childFile0000001", "Slides.pdf", b"slides")
    drive.link_folder(child, course)  # Course -> Child -> Course -> ...
    found = drive.client().list_files("handouts")
    assert [f.name for f in found] == ["Slides.pdf"]
    assert drive.list_calls < 10


# ---- caching of the folders found --------------------------------------------------------------
def test_known_folders_are_asked_about_together_on_the_next_search(drive):
    folder = "handouts"
    for level in range(5):
        folder = drive.add_folder(folder, f"cacheLevel{level:04d}", f"Level {level}")
    drive.add(folder, "cacheBottomFile1", "ACC311 - Bottom.pdf", b"bottom")
    client = drive.client()
    first = client.list_files("handouts")
    assert drive.list_calls == 6  # one request per level the first time
    lookups = len([q for q in drive.queries if "application/vnd.google-apps.folder" in q])
    second = client.list_files("handouts")
    assert drive.list_calls == 7  # ONE request the second time: every known folder at once
    assert second == first
    assert len([q for q in drive.queries if "application/vnd.google-apps.folder" in q]) == lookups


def test_a_new_folder_is_found_on_the_next_search(drive):
    top = drive.add_folder("handouts", "topFolder000001", "ACC311")
    drive.add(top, "topFile00000001", "Old.pdf", b"old")
    client = drive.client()
    assert names(client.list_files("handouts")) == ["Old.pdf"]
    new = drive.add_folder(top, "newFolder000001", "Fall 2025")
    newer = drive.add_folder(new, "newerFolder0001", "Week 1")
    drive.add(newer, "newFile00000001", "New.pdf", b"new")
    assert names(client.list_files("handouts")) == ["New.pdf", "Old.pdf"]
    assert names(client.list_files("handouts")) == ["New.pdf", "Old.pdf"]  # and it is remembered


def test_a_deleted_or_moved_away_folder_drops_out_of_the_results(drive):
    keep = drive.add_folder("handouts", "keepFolder00001", "Keep")
    gone = drive.add_folder("handouts", "goneFolder00001", "Gone")
    moved = drive.add_folder("handouts", "movedFolder0001", "Moved")
    drive.add(keep, "keepFile0000001", "Keep.pdf", b"keep")
    drive.add(gone, "goneFile0000001", "Gone.pdf", b"gone")
    drive.add(moved, "movedFile000001", "Moved.pdf", b"moved")
    client = drive.client()
    assert names(client.list_files("handouts")) == ["Gone.pdf", "Keep.pdf", "Moved.pdf"]
    del drive.tree[gone]  # deleted
    drive.tree[moved] = ("Moved", "somewhereElse0001")  # moved outside the category folder
    assert names(client.list_files("handouts")) == ["Keep.pdf"]


def test_the_library_listing_is_still_remembered_for_a_minute(drive, tmp_path):
    course_tree(drive, "handouts")
    now = [0.0]
    library = make_library(drive, tmp_path, now=now)
    library.find("handouts", "ACC311")
    calls = drive.list_calls
    now[0] = 59
    library.find("handouts", "ACC312")
    assert drive.list_calls == calls  # no new Drive request inside the minute
    now[0] = 61
    library.find("handouts", "ACC311")
    assert drive.list_calls > calls


# ---- pagination ----------------------------------------------------------------------------------
def test_every_page_of_a_long_listing_is_read(drive):
    drive.page_size = 2
    for number in range(7):
        drive.add("handouts", f"flatFile{number:06d}", f"ACC311 - Part {number}.pdf", f"p{number}".encode())
    found = drive.client().list_files("handouts")
    assert len(found) == 7
    assert drive.list_calls == math.ceil(7 / 2)


def test_pages_are_followed_inside_nested_folders_too(drive, tmp_path):
    drive.page_size = 3
    course = drive.add_folder("midterm_files", "pagedCourse0001", "ACC311")
    sub = drive.add_folder(course, "pagedSubfolder01", "Papers")
    for number in range(8):
        drive.add(sub, f"pagedFile{number:06d}", f"Paper {number}.pdf", f"q{number}".encode())
    for number in range(5):
        drive.add(course, f"pagedTop{number:07d}", f"Top {number}.pdf", f"t{number}".encode())
    found = make_library(drive, tmp_path).find("midterm_files", "ACC311")
    assert len(found) == 13


def test_many_folders_are_searched_in_groups_not_one_request_each(drive):
    for number in range(95):
        drive.add_folder("handouts", f"manyFolder{number:05d}", f"Course {number}")
    last = drive.add_folder("handouts", "manyFolderLast01", "ACC311")
    drive.add(last, "manyFileLast0001", "Final.pdf", b"final")
    client = drive.client()
    assert [f.name for f in client.list_files("handouts")] == ["Final.pdf"]
    assert drive.list_calls <= 5  # not 97
    assert max(q.count(" in parents") for q in drive.queries) <= 40
    before = drive.list_calls
    client.list_files("handouts")
    assert drive.list_calls - before <= 3


# ---- empty, unreadable and failing --------------------------------------------------------------
def test_empty_folders_and_empty_categories_give_an_empty_list(drive):
    drive.add_folder("handouts", "emptyOne0000001", "Empty one")
    inner = drive.add_folder("handouts", "emptyTwo0000001", "Empty two")
    drive.add_folder(inner, "emptyThree00001", "Empty three")
    client = drive.client()
    assert client.list_files("handouts") == []
    assert client.list_files("assignments") == []


def test_shortcuts_and_google_forms_are_not_followed_or_sent(drive):
    course = drive.add_folder("handouts", "formsCourse00001", "ACC311")
    drive.add(course, "realFile0000001", "Real.pdf", b"real")
    drive.add_other(course, "shortcut0000001", "Link to elsewhere", b"", "application/vnd.google-apps.shortcut")
    drive.add_other(course, "form000000001x", "Quiz form", b"", "application/vnd.google-apps.form")
    assert [f.name for f in drive.client().list_files("handouts")] == ["Real.pdf"]


def test_a_drive_error_while_searching_is_reported_and_nothing_half_done_is_remembered(drive):
    folder = "handouts"
    for level in range(4):
        folder = drive.add_folder(folder, f"errLevel{level:06d}", f"Level {level}")
    drive.add(folder, "errBottomFile001", "ACC311 - Bottom.pdf", b"bottom")
    client = drive.client()
    drive.fail_list_after = 2
    with pytest.raises(DriveError, match="500"):
        client.list_files("handouts")
    drive.fail_list_after = None
    assert [f.name for f in client.list_files("handouts")] == ["ACC311 - Bottom.pdf"]


def test_the_token_is_still_sent_with_every_search_request(drive):
    course_tree(drive, "handouts")
    drive.client().list_files("handouts")
    assert all(r.headers["authorization"] == f"Bearer {SECRET}" for r in drive.requests)


def test_only_valid_folder_ids_are_put_into_a_query(drive):
    course_tree(drive, "handouts")
    drive.client().list_files("handouts")
    for query in drive.queries:
        for folder_id in re.findall(r"'([^']+)' in parents", query):
            assert FOLDER_ID_PATTERN.fullmatch(folder_id)


def test_the_old_pdf_listing_still_works_and_now_reaches_nested_pdfs(drive):
    course_tree(drive, "midterm_files")
    pdfs = drive.client().list_pdfs("midterm_files")
    assert all(f.is_pdf for f in pdfs)
    assert "Midterm 2023.pdf" in names(pdfs) and "Buried.txt" not in names(pdfs)


def test_download_still_works_for_a_file_found_in_a_nested_folder(drive, tmp_path):
    course_tree(drive, "handouts")
    library = make_library(drive, tmp_path)
    buried = next(f for f in library.find("handouts", "ACC311") if f.name == "Buried.txt")
    stored = library.local_copy(buried)
    assert stored.endswith(".txt") and library.path_of(stored).read_bytes() == b"hh-buried"


def test_the_client_type_is_unchanged(drive):
    assert isinstance(drive.client(), DriveClient)