"""The four approved categories and book codes."""

import pytest

from backend.materials import categories
from backend.materials.upload import MATERIAL_TYPES as UPLOAD_TYPES
from backend.services import material_service
from tests.helpers import make_pdf
from tests.test_materials import BIOLOGY, Env

GROUP_A = "120363000000000001@g.us"


def test_only_the_four_new_categories_exist():
    expected = {"handouts", "midterm_files", "final_term_files", "assignments"}
    assert categories.MATERIAL_TYPES == expected
    assert UPLOAD_TYPES == expected
    assert material_service.MATERIAL_TYPES == expected
    assert set(categories.CATEGORY_LABELS) == expected == set(categories.DRIVE_PATHS)


def test_the_drive_folder_mapping_matches_your_structure():
    assert categories.DRIVE_PATHS == {
        "handouts": "Notes/Handouts",
        "midterm_files": "Notes/Midterm Files",
        "final_term_files": "Notes/Final Term Files",
        "assignments": "Assignments",
    }
    assert categories.MENU_CHOICES == {
        "1": "handouts",
        "2": "midterm_files",
        "3": "final_term_files",
    }


@pytest.mark.parametrize(
    "old", ["notes", "assignment", "past_paper", "papers", "Handouts", ""]
)
def test_old_and_misspelled_categories_are_rejected_on_upload(tmp_path, old):
    env = Env(tmp_path)
    result = env.ingest(
        make_pdf(tmp_path / "a.pdf", BIOLOGY), [GROUP_A], material_type=old
    )
    assert (result.ok, result.status) == (
        False,
        "rejected",
    ) and "type" in result.message
    assert env.materials() == [] and env.store.count() == 0


@pytest.mark.parametrize("new", sorted(categories.MATERIAL_TYPES))
def test_each_new_category_is_accepted(tmp_path, new):
    env = Env(tmp_path)
    result = env.ingest(
        make_pdf(tmp_path / "a.pdf", BIOLOGY), [GROUP_A], material_type=new
    )
    assert result.ok and env.materials()[0].material_type == new


def test_a_book_code_is_stored_in_capitals_and_bad_ones_are_rejected(tmp_path):
    from backend.database import session_scope
    from backend.materials.upload import ingest_pdf

    env = Env(tmp_path)
    pdf = make_pdf(tmp_path / "a.pdf", BIOLOGY)

    def ingest(code):
        with session_scope(env.sessions) as session:
            return ingest_pdf(
                source=pdf,
                title="T",
                subject="",
                material_type="handouts",
                group_ids=[GROUP_A],
                uploader="o",
                session=session,
                store=env.store,
                embedder=env.embedder,
                settings=env.settings,
                book_code=code,
            )

    assert "book code" in ingest("not valid!").message
    assert "book code" in ingest("x").message
    assert env.materials() == []
    assert ingest(" cs101 ").ok
    assert env.materials()[0].book_code == "CS101"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cs101", "CS101"),
        (" CS-101 ", "CS-101"),
        ("bio_2", "BIO_2"),
        ("A1", "A1"),
        ("", None),
        (None, None),
        ("c", None),
        ("cs 101", None),
        ("???", None),
        ("-abc", None),
        ("x" * 21, None),
        ("../etc", None),
    ],
)
def test_book_code_normalisation(text, expected):
    assert categories.normalize_book_code(text) == expected


@pytest.mark.parametrize(
    ("name", "code", "title"),
    [
        ("CS101 - Lecture 1.pdf", "CS101", "Lecture 1"),
        ("cs101 Lecture 1.PDF", "CS101", "Lecture 1"),
        ("MTH202-Midterm 2024.pdf", "MTH202", "Midterm 2024"),
        ("CS101.pdf", "CS101", "CS101"),
        ("Lecture 1.pdf", None, None),
        ("notes.pdf", None, None),
        ("???.pdf", None, None),
    ],
)
def test_book_code_and_title_from_a_drive_file_name(name, code, title):
    found = categories.book_code_from_filename(name)
    assert found == code
    if code:
        assert categories.title_from_filename(name, found) == title


def test_listing_only_returns_valid_categories_and_codes(tmp_path):
    from backend.database import session_scope

    env = Env(tmp_path)
    env.ingest(
        make_pdf(tmp_path / "a.pdf", BIOLOGY), [GROUP_A], material_type="handouts"
    )
    with session_scope(env.sessions) as session:
        assert material_service.list_materials(session, GROUP_A, "notes") == []
        assert (
            material_service.list_materials(session, GROUP_A, "handouts", "???") == []
        )
        assert material_service.list_materials(session, GROUP_A, "handouts") != []
        assert material_service.list_materials(session, "other@g.us", "handouts") == []