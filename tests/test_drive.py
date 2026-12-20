"""Google Drive access, tested against a FAKE Drive (no real credentials are used).

These tests prove our own logic: folder lookup, searching, caching, validation,
failures and that secrets never leak. They do NOT prove that a real Google account
works; that needs your credentials (run scripts/check_drive.py).
"""

import os

import httpx
import pytest

from backend.config import Settings
from backend.materials.categories import MATERIAL_TYPES, file_matches_book_code
from backend.materials.drive import (
    FOLDER_SETTING,
    DriveClient,
    DriveError,
    DriveFile,
    clean_folder_id,
    config_problems,
    file_extension,
    folder_ids_from_settings,
)
from backend.services.drive_library import DriveLibrary
from tests.fake_drive import API_KEY, FOLDERS, ROOT_ID, SECRET, FakeDrive


@pytest.fixture(autouse=True)
def ignore_real_settings(monkeypatch):
    """These tests must behave the same on every machine: hide any real setting that
    is present as an environment variable (settings() below already ignores .env)."""
    for name in list(os.environ):
        if name.lower() in Settings.model_fields:
            monkeypatch.delenv(name)


@pytest.fixture
def drive(tmp_path):
    return FakeDrive(tmp_path)


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)  # tests must never read the real .env


# ---- configuration (nothing is assumed: missing config is reported) ---------------
def test_every_category_has_one_optional_folder_setting():
    assert set(FOLDER_SETTING) == MATERIAL_TYPES
    assert len(set(FOLDER_SETTING.values())) == 4
    for attribute in FOLDER_SETTING.values():
        assert getattr(settings(), attribute) == ""


def test_a_fresh_installation_reports_what_is_missing():
    problems = config_problems(settings())
    assert len(problems) == 2
    assert any(
        "GOOGLE_SERVICE_ACCOUNT_FILE" in p and "DRIVE_API_KEY" in p for p in problems
    )
    assert any("DRIVE_FOLDER_ID" in p for p in problems)


def test_the_root_folder_plus_one_credential_is_enough(tmp_path):
    assert config_problems(settings(drive_api_key="k", drive_folder_id=ROOT_ID)) == []
    key = tmp_path / "key.json"
    key.write_text("{}")
    assert (
        config_problems(
            settings(google_service_account_file=str(key), drive_folder_id=ROOT_ID)
        )
        == []
    )


def test_four_category_folders_work_without_a_root_folder():
    ids = {attr: FOLDERS[cat] for cat, attr in FOLDER_SETTING.items()}
    assert config_problems(settings(drive_api_key="k", **ids)) == []
    assert folder_ids_from_settings(settings(**ids)) == FOLDERS
    ids.pop("drive_midterm_folder_id")  # one missing and no root: reported
    assert any(
        "DRIVE_FOLDER_ID" in p
        for p in config_problems(settings(drive_api_key="k", **ids))
    )


def test_malformed_configuration_is_reported(tmp_path):
    problems = " ".join(
        config_problems(
            settings(
                google_service_account_file=str(tmp_path / "missing.json"),
                drive_folder_id="bad id!",
                drive_handouts_folder_id="also bad",
            )
        )
    )
    assert "does not point to an existing file" in problems
    assert "DRIVE_FOLDER_ID does not look like" in problems
    assert "DRIVE_HANDOUTS_FOLDER_ID does not look like" in problems


def test_a_pasted_drive_link_is_accepted_as_a_folder_id():
    link = "https://drive.google.com/drive/folders/1AbC_defGHI-jkLMNopq?usp=drive_link"
    assert clean_folder_id(link) == "1AbC_defGHI-jkLMNopq"
    assert clean_folder_id("  1AbC_defGHI-jkLMNopq  ") == "1AbC_defGHI-jkLMNopq"
    assert clean_folder_id("https://drive.google.com/file/d/xyz/view") != "xyz"
    assert config_problems(settings(drive_api_key="k", drive_folder_id=link)) == []
    bad = settings(
        drive_api_key="k", drive_folder_id="https://drive.google.com/file/d/xyz/view"
    )
    assert any("DRIVE_FOLDER_ID" in p for p in config_problems(bad))


def test_from_settings_refuses_to_start_with_missing_configuration():
    with pytest.raises(DriveError, match="not configured"):
        DriveClient.from_settings(settings())
    assert DriveClient.from_settings(
        settings(drive_api_key="k", drive_folder_id=ROOT_ID)
    )


def test_invalid_ids_and_missing_credentials_are_refused_early():
    for bad in ("x' or '1'='1", "short", "has space in it id", "../../etc/passwd"):
        with pytest.raises(DriveError):
            DriveClient({"handouts": bad}, lambda: SECRET)
        with pytest.raises(DriveError):
            DriveClient({}, lambda: SECRET, root_folder_id=bad)
    with pytest.raises(DriveError, match="Unknown category"):
        DriveClient({"notes": FOLDERS["handouts"]}, lambda: SECRET)
    with pytest.raises(DriveError, match="No Drive credentials"):
        DriveClient({}, root_folder_id=ROOT_ID)


# ---- finding the folders ---------------------------------------------------------------
def test_category_folders_are_found_by_name_inside_the_root(drive):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["handout"])
    drive.add_pdf("midterm_files", "m1aaaaaaaaaa", "CS301 - M.pdf", ["midterm"])
    drive.add_pdf("assignments", "a1aaaaaaaaaa", "CS301 - A.pdf", ["assignment"])
    client = drive.client()
    assert [f.name for f in client.list_pdfs("handouts")] == ["CS301 - H.pdf"]
    assert [f.name for f in client.list_pdfs("midterm_files")] == ["CS301 - M.pdf"]
    assert [f.name for f in client.list_pdfs("assignments")] == ["CS301 - A.pdf"]
    assert client.list_pdfs("final_term_files") == []


def test_found_folders_are_remembered(drive):
    client = drive.client()
    client.list_pdfs("handouts")
    folder_lookups = len(
        [q for q in drive.queries if "application/vnd.google-apps.folder" in q]
    )
    client.list_pdfs("handouts")
    assert (
        len([q for q in drive.queries if "application/vnd.google-apps.folder" in q])
        == folder_lookups
    )


def test_directly_given_folder_ids_skip_the_name_lookup(drive):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["handout"])
    client = drive.client(FOLDERS, root="")
    assert [f.name for f in client.list_pdfs("handouts")] == ["CS301 - H.pdf"]
    assert not any("application/vnd.google-apps.folder" in q for q in drive.queries)


def test_a_missing_subfolder_or_missing_configuration_is_explained(drive):
    with pytest.raises(DriveError, match=r"'Notes/Handouts' was not found"):
        drive.client(root="otherRoot0000000001").list_pdfs("handouts")
    with pytest.raises(
        DriveError, match="No Drive folder is configured for assignments"
    ):
        drive.client({"handouts": FOLDERS["handouts"]}, root="").list_pdfs(
            "assignments"
        )


def test_check_folders_proves_every_folder_is_a_folder(drive):
    names = drive.client().check_folders()
    assert names == {
        "handouts": "Handouts",
        "midterm_files": "Midterm Files",
        "final_term_files": "Final Term Files",
        "assignments": "Assignments",
    }
    drive.bad_folder = True
    with pytest.raises(DriveError, match="not a folder"):
        drive.client().check_folders()


# ---- credentials never leak --------------------------------------------------------------
def test_the_service_account_token_is_sent_but_never_shown_in_errors(drive):
    drive.client().list_pdfs("handouts")
    assert all(r.headers["authorization"] == f"Bearer {SECRET}" for r in drive.requests)
    drive.status = 403
    with pytest.raises(DriveError) as error:
        drive.client().list_pdfs("handouts")
    assert "403" in str(error.value) and SECRET not in str(error.value)


def test_api_key_mode_works_and_the_key_never_appears_in_errors(tmp_path):
    drive = FakeDrive(tmp_path, require="key")
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["handout"])
    client = drive.client()
    assert [f.name for f in client.list_pdfs("handouts")] == ["CS301 - H.pdf"]
    assert all("authorization" not in r.headers for r in drive.requests)
    assert all(r.url.params["key"] == API_KEY for r in drive.requests)
    wrong = DriveClient(
        {}, http=drive.http(), api_key="WRONG-KEY-123", root_folder_id=ROOT_ID
    )
    with pytest.raises(DriveError) as error:
        wrong.list_pdfs("handouts")
    assert "401" in str(error.value)
    assert "WRONG-KEY-123" not in str(error.value) and API_KEY not in str(error.value)


def test_the_api_key_never_reaches_the_logs(tmp_path, caplog):
    import logging

    drive = FakeDrive(tmp_path, require="key")
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["handout"])
    with caplog.at_level(logging.INFO):  # the backend runs at INFO level
        client = drive.client()
        client.download(client.list_pdfs("handouts")[0], tmp_path / "h.pdf", 1_000_000)
    assert API_KEY not in caplog.text and "key=" not in caplog.text


def test_network_failures_become_clear_errors(drive):
    drive.explode = True
    with pytest.raises(DriveError, match="Could not reach Drive"):
        drive.client().list_pdfs("handouts")
    with pytest.raises(DriveError, match="Could not reach Drive"):
        drive.client().check_folders()


# ---- downloading and PDF validation ---------------------------------------------------
def test_a_pdf_is_downloaded(drive, tmp_path):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["handout"])
    file = drive.client().list_pdfs("handouts")[0]
    saved = drive.client().download(file, tmp_path / "out" / "h.pdf", 1_000_000)
    assert saved.read_bytes().startswith(b"%PDF-")
    assert not list((tmp_path / "out").glob("*.part"))


def test_downloads_that_are_not_pdfs_are_refused_and_leave_nothing_behind(
    drive, tmp_path
):
    drive.add("handouts", "fake1aaaaaaa", "CS301 - fake.pdf", b"<html>not a pdf</html>")
    file = drive.client().list_pdfs("handouts")[0]
    with pytest.raises(DriveError, match="not a valid PDF"):
        drive.client().download(file, tmp_path / "out" / "f.pdf", 1_000_000)
    assert list((tmp_path / "out").iterdir()) == []


def test_oversized_files_are_refused(drive, tmp_path):
    drive.add("handouts", "big1aaaaaaaa", "CS301 - big.pdf", b"%PDF-" + b"0" * 5000)
    client = drive.client()
    listed = client.list_pdfs("handouts")[0]
    with pytest.raises(DriveError, match="larger than"):  # size known up front
        client.download(listed, tmp_path / "a.pdf", 1000)
    unknown_size = DriveFile(listed.id, listed.name, None)  # caught while streaming
    with pytest.raises(DriveError, match="larger than"):
        client.download(unknown_size, tmp_path / "b.pdf", 1000)
    assert not (tmp_path / "b.pdf").exists() and not list(tmp_path.glob("*.part"))


def test_download_failures_are_reported(drive, tmp_path):
    client = drive.client()
    with pytest.raises(DriveError, match="404"):
        client.download(DriveFile("missingfile123", "x.pdf"), tmp_path / "x.pdf", 1000)
    with pytest.raises(DriveError, match="not valid"):
        client.download(DriveFile("bad id/../x", "x.pdf"), tmp_path / "y.pdf", 1000)
    drive.explode = True
    with pytest.raises(DriveError, match="Download failed"):
        client.download(DriveFile("missingfile123", "x.pdf"), tmp_path / "z.pdf", 1000)


# ---- matching book codes -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "code", "expected"),
    [
        ("CS301 - Lecture 1.pdf", "CS301", True),
        ("cs301_midterm.PDF", "CS301", True),
        ("CS301.pdf", "cs301", True),
        ("CS301-Final 2024.pdf", "CS301", True),
        ("CS3010 other course.pdf", "CS301", False),
        ("CS302 - x.pdf", "CS301", False),
        ("Lecture CS301.pdf", "CS301", False),
        ("CS301 - x.pdf", "???", False),
        ("CS301 - x.pdf", "", False),
    ],
)
def test_a_file_matches_a_book_code_only_at_the_start_of_its_name(name, code, expected):
    assert file_matches_book_code(name, code) is expected


# ---- the library: find + keep a local copy -----------------------------------------------
def make_library(drive, tmp_path, now):
    return DriveLibrary(
        drive.client(), tmp_path / "uploads", 1_000_000, 60, clock=lambda: now[0]
    )


def test_the_library_finds_files_by_category_and_book_code(drive, tmp_path):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - B lecture.pdf", ["b"])
    drive.add_pdf("handouts", "h2aaaaaaaaaa", "cs301_a lecture.pdf", ["a"])
    drive.add_pdf("handouts", "h3aaaaaaaaaa", "CS3010 other.pdf", ["x"])
    drive.add_pdf("handouts", "h4aaaaaaaaaa", "CS302 - other.pdf", ["y"])
    drive.add_pdf("midterm_files", "m1aaaaaaaaaa", "CS301 - M.pdf", ["m"])
    library = make_library(drive, tmp_path, [0.0])
    names = [f.name for f in library.find("handouts", "CS301")]
    assert names == [
        "CS301 - B lecture.pdf",
        "cs301_a lecture.pdf",
    ]  # by name, ignoring case
    assert [f.name for f in library.find("midterm_files", "cs301")] == ["CS301 - M.pdf"]
    assert library.find("assignments", "CS301") == []
    assert library.find("handouts", "ZZ999") == []


def test_the_folder_listing_is_remembered_for_a_minute(drive, tmp_path):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["h"])
    now = [0.0]
    library = make_library(drive, tmp_path, now)
    library.find("handouts", "CS301")
    now[0] = 59
    library.find("handouts", "CS301")
    assert drive.list_calls == 1
    drive.add_pdf("handouts", "h2aaaaaaaaaa", "CS301 - New.pdf", ["new"])
    now[0] = 61  # a minute later a newly added file shows up
    assert len(library.find("handouts", "CS301")) == 2
    assert drive.list_calls == 2


def test_a_local_copy_is_made_once_and_renewed_when_the_file_changes(drive, tmp_path):
    drive.add_pdf(
        "handouts",
        "h1aaaaaaaaaa",
        "CS301 - H.pdf",
        ["version one"],
        modified="2026-01-01T00:00:00Z",
    )
    now = [0.0]
    library = make_library(drive, tmp_path, now)
    file = library.find("handouts", "CS301")[0]
    first = library.local_copy(file)
    assert library.local_copy(file) == first and drive.download_calls == 1
    assert (tmp_path / "uploads" / first).read_bytes().startswith(b"%PDF-")
    assert first.startswith("drive_h1aaaaaaaaaa_") and first.endswith(".pdf")
    # the teacher replaces the file in Drive: a new copy is made
    drive.files[FOLDERS["handouts"]].clear()
    drive.add_pdf(
        "handouts",
        "h1aaaaaaaaaa",
        "CS301 - H.pdf",
        ["version two"],
        modified="2026-02-02T00:00:00Z",
    )
    now[0] = 100
    changed = library.local_copy(library.find("handouts", "CS301")[0])
    assert changed != first and drive.download_calls == 2


def test_library_errors_are_raised_not_hidden(drive, tmp_path):
    drive.add("handouts", "fake1aaaaaaa", "CS301 - fake.pdf", b"<html>no</html>")
    library = make_library(drive, tmp_path, [0.0])
    file = library.find("handouts", "CS301")[0]
    with pytest.raises(DriveError, match="not a valid PDF"):
        library.local_copy(file)
    assert list((tmp_path / "uploads").glob("drive_*")) == []
    drive.status = 500
    with pytest.raises(DriveError, match="500"):
        make_library(drive, tmp_path, [0.0]).find("handouts", "CS301")


def test_the_library_is_safe_with_parallel_requests(drive, tmp_path):
    import threading

    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - H.pdf", ["h"])
    library = make_library(drive, tmp_path, [0.0])
    file = library.find("handouts", "CS301")[0]
    names = []
    threads = [
        threading.Thread(target=lambda: names.append(library.local_copy(file)))
        for _ in range(6)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(set(names)) == 1 and drive.download_calls == 1


def test_no_credentials_appear_in_the_default_settings():
    text = repr(settings().model_dump(mode="json"))
    assert "BEGIN PRIVATE KEY" not in text
    assert httpx  # (the fake Drive uses httpx.MockTransport)

# ---- every file format, not only PDFs ------------------------------------------------
def test_every_format_is_listed_and_the_pdf_list_keeps_only_pdfs(drive):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Lecture.pdf", ["x"])
    drive.add_other("handouts", "w1aaaaaaaaaa", "CS301 - Notes.docx")
    drive.add_other("handouts", "t1aaaaaaaaaa", "CS301 - Readme.txt")
    drive.add_other("handouts", "c1aaaaaaaaaa", "CS301 - Code.cpp")
    client = drive.client()
    assert [f.name for f in client.list_files("handouts")] == [  # Drive lists them by name
        "CS301 - Code.cpp",
        "CS301 - Lecture.pdf",
        "CS301 - Notes.docx",
        "CS301 - Readme.txt",
    ]
    assert [f.name for f in client.list_pdfs("handouts")] == ["CS301 - Lecture.pdf"]


def test_the_library_finds_any_format_unless_asked_for_pdfs_only(drive, tmp_path):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS301 - Lecture.pdf", ["x"])
    drive.add_other("handouts", "w1aaaaaaaaaa", "CS301 - Notes.docx")
    drive.add_other("handouts", "c1aaaaaaaaaa", "CS301 - Code.cpp")
    library = make_library(drive, tmp_path, [0.0])
    assert [f.name for f in library.find("handouts", "CS301")] == [
        "CS301 - Code.cpp",
        "CS301 - Lecture.pdf",
        "CS301 - Notes.docx",
    ]
    only_pdfs = library.find("handouts", "CS301", pdf_only=True)
    assert [f.name for f in only_pdfs] == ["CS301 - Lecture.pdf"]


def test_a_copy_keeps_the_extension_of_its_file(drive, tmp_path):
    drive.add_other("handouts", "w1aaaaaaaaaa", "CS301 - Notes.docx", b"PK-word")
    drive.add_other("handouts", "c1aaaaaaaaaa", "CS301 - Code.cpp", b"int main() {}")
    library = make_library(drive, tmp_path, [0.0])
    for file in library.find("handouts", "CS301"):
        stored = library.local_copy(file)
        assert stored.endswith(file_extension(file.name))
        assert library.path_of(stored).read_bytes()  # a non-PDF is not checked for PDF bytes
    assert drive.download_calls == 2


@pytest.mark.parametrize(
    ("name", "extension"),
    [
        ("Notes.DOCX", ".docx"),
        ("main.cpp", ".cpp"),
        ("CS301 - Lecture 1.pdf", ".pdf"),
        ("archive.tar.gz", ".gz"),
        ("no extension", ".bin"),
        ("weird.ext/../../x", ".bin"),
        ("strange.thisisfartoolong", ".bin"),
    ],
)
def test_the_extension_of_a_file_name(name, extension):
    assert file_extension(name) == extension


def test_google_docs_sheets_and_slides_are_exported_as_office_files(drive, tmp_path):
    drive.add_other("handouts", "gd1aaaaaaaaa", "CS301 - Notes", b"word", "application/vnd.google-apps.document")
    drive.add_other("handouts", "gs1aaaaaaaaa", "CS301 - Marks.xlsx", b"sheet", "application/vnd.google-apps.spreadsheet")
    drive.add_other("handouts", "gp1aaaaaaaaa", "CS301 - Slides", b"slides", "application/vnd.google-apps.presentation")
    drive.add_other("handouts", "gf1aaaaaaaaa", "CS301 - Quiz form", b"", "application/vnd.google-apps.form")
    drive.add_other("handouts", "gx1aaaaaaaaa", "CS301 - Link", b"", "application/vnd.google-apps.shortcut")
    client = drive.client()
    files = client.list_files("handouts")
    assert [f.name for f in files] == [  # the form and the shortcut are left out
        "CS301 - Marks.xlsx",  # already ends with the extension: not added twice
        "CS301 - Notes.docx",
        "CS301 - Slides.pptx",
    ]
    notes = next(f for f in files if f.name == "CS301 - Notes.docx")
    saved = client.download(notes, tmp_path / "out" / "notes.docx", 1_000_000)
    assert saved.read_bytes() == b"word"
    assert drive.exports == [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ]


def test_sending_allows_60_mb_by_default_and_reading_pdfs_stays_at_20():
    config = settings()
    assert config.max_send_mb == 60
    assert config.max_pdf_mb == 20