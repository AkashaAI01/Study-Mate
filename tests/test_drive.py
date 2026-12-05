"""Google Drive integration, tested against a FAKE Drive (no real credentials are used).

These tests prove our own logic: folder mapping, searching, validation, failures and
access control. They do NOT prove that a real Google account works; that needs your
service account and folder IDs (see README: Google Drive).
"""

import json

import httpx
import pytest
from sqlalchemy import select

from backend.config import Settings
from backend.database import session_scope
from backend.materials.categories import MATERIAL_TYPES
from backend.materials.drive import (
    FOLDER_SETTING,
    DriveClient,
    DriveError,
    DriveFile,
    clean_folder_id,
    config_problems,
    folder_ids_from_settings,
)
from backend.models.material import Material, MaterialGroup
from backend.services.drive_sync import sync_drive
from tests.helpers import GROUP, Stack, make_pdf

SECRET = "SECRET-TOKEN-VALUE"
FOLDERS = {
    "handouts": "folderHandouts000001",
    "midterm_files": "folderMidterm0000002",
    "final_term_files": "folderFinalTerm000003",
    "assignments": "folderAssignments00004",
}
GROUP_B = "120363000000000002@g.us"


class FakeDrive:
    """Answers the few Drive REST calls we use, from a dict of folders."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.files: dict[str, list[tuple[str, str, bytes | None]]] = {
            f: [] for f in FOLDERS.values()
        }
        self.status: int | None = None  # force an error status
        self.explode = False  # simulate a network failure
        self.queries: list[str] = []
        self.auth_headers: list[str] = []

    def add(self, category, file_id, name, content: bytes):
        self.files[FOLDERS[category]].append((file_id, name, content))

    def add_pdf(self, category, file_id, name, pages):
        pdf = make_pdf(self.tmp / f"{file_id}.pdf", pages)
        self.add(category, file_id, name, pdf.read_bytes())

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.explode:
            raise httpx.ConnectError("no network")
        self.auth_headers.append(request.headers.get("authorization", ""))
        if self.status:
            return httpx.Response(
                self.status, json={"error": {"message": "forced failure"}}
            )
        path = request.url.path
        params = dict(request.url.params)
        if path == "/drive/v3/files":
            query = params["q"]
            self.queries.append(query)
            folder = query.split("'")[1]
            rows = [
                {"id": i, "name": n, "size": str(len(c))}
                for i, n, c in self.files.get(folder, [])
            ]
            assert "mimeType='application/pdf'" in query and "trashed=false" in query
            return httpx.Response(200, json={"files": rows})
        file_id = path.rsplit("/", 1)[-1]
        if file_id in self.files:  # a folder lookup
            kind = "application/vnd.google-apps.folder"
            if file_id == FOLDERS["assignments"] and getattr(self, "bad_folder", False):
                kind = "application/pdf"
            return httpx.Response(
                200, json={"id": file_id, "name": "Folder", "mimeType": kind}
            )
        for entries in self.files.values():
            for fid, _name, content in entries:
                if fid == file_id and params.get("alt") == "media":
                    return httpx.Response(200, content=content)
        return httpx.Response(404, json={"error": {"message": "not found"}})

    def client(self, folders=None) -> DriveClient:
        http = httpx.Client(transport=httpx.MockTransport(self.handler))
        return DriveClient(
            FOLDERS if folders is None else folders, lambda: SECRET, http
        )


@pytest.fixture
def drive(tmp_path):
    return FakeDrive(tmp_path)


# ---- configuration (nothing is fabricated: missing config is reported) -------------
def test_every_category_has_exactly_one_folder_setting():
    assert set(FOLDER_SETTING) == MATERIAL_TYPES
    assert len(set(FOLDER_SETTING.values())) == 4
    for attribute in FOLDER_SETTING.values():
        assert (
            getattr(Settings(_env_file=None), attribute) == ""
        )  # nothing is assumed to be configured


def test_a_fresh_installation_reports_everything_that_is_missing():
    problems = config_problems(Settings(_env_file=None))
    assert any("GOOGLE_SERVICE_ACCOUNT_FILE" in p for p in problems)
    for attribute in FOLDER_SETTING.values():
        assert any(attribute.upper() in p for p in problems)
    assert len(problems) == 5


def test_folder_mapping_and_validation_of_configuration(tmp_path):
    key = tmp_path / "key.json"
    key.write_text("{}")
    settings = Settings(
        _env_file=None,
        google_service_account_file=str(key),
        drive_handouts_folder_id=FOLDERS["handouts"],
        drive_midterm_folder_id=FOLDERS["midterm_files"],
        drive_final_term_folder_id=FOLDERS["final_term_files"],
        drive_assignments_folder_id=FOLDERS["assignments"],
    )
    assert folder_ids_from_settings(settings) == FOLDERS
    assert config_problems(settings) == []
    broken = settings.model_copy(
        update={
            "drive_handouts_folder_id": "bad id!",
            "google_service_account_file": str(tmp_path / "no.json"),
        }
    )
    problems = " ".join(config_problems(broken))
    assert "DRIVE_HANDOUTS_FOLDER_ID does not look like" in problems
    assert "does not point to an existing file" in problems


def test_from_settings_refuses_to_start_with_missing_configuration():
    with pytest.raises(DriveError, match="not configured"):
        DriveClient.from_settings(Settings(_env_file=None))


def test_invalid_folder_ids_are_refused_before_any_query():
    for bad in ("x' or '1'='1", "short", "has space in it id", "../../etc/passwd"):
        with pytest.raises(DriveError):
            DriveClient({"handouts": bad}, lambda: SECRET)
    with pytest.raises(DriveError, match="Unknown category"):
        DriveClient({"notes": FOLDERS["handouts"]}, lambda: SECRET)


# ---- searching ----------------------------------------------------------------------
def test_each_category_searches_only_its_own_folder(drive):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS101 - H.pdf", ["handout"])
    drive.add_pdf("midterm_files", "m1aaaaaaaaaa", "CS101 - M.pdf", ["midterm"])
    client = drive.client()
    assert [f.name for f in client.list_pdfs("handouts")] == ["CS101 - H.pdf"]
    assert [f.name for f in client.list_pdfs("midterm_files")] == ["CS101 - M.pdf"]
    assert client.list_pdfs("assignments") == []
    assert [q.split("'")[1] for q in drive.queries] == [
        FOLDERS["handouts"],
        FOLDERS["midterm_files"],
        FOLDERS["assignments"],
    ]


def test_a_category_without_a_configured_folder_cannot_be_searched(drive):
    client = drive.client({"handouts": FOLDERS["handouts"]})
    with pytest.raises(
        DriveError, match="No Drive folder is configured for assignments"
    ):
        client.list_pdfs("assignments")


def test_check_folders_proves_each_id_is_a_folder(drive):
    assert drive.client().check_folders() == dict.fromkeys(FOLDERS, "Folder")
    drive.bad_folder = True
    with pytest.raises(DriveError, match="not a folder"):
        drive.client().check_folders()


def test_the_token_is_sent_but_never_shown_in_errors(drive):
    drive.client().list_pdfs("handouts")
    assert drive.auth_headers == [f"Bearer {SECRET}"]
    drive.status = 403
    with pytest.raises(DriveError) as error:
        drive.client().list_pdfs("handouts")
    assert "403" in str(error.value) and SECRET not in str(error.value)


def test_network_failures_become_clear_errors(drive):
    drive.explode = True
    with pytest.raises(DriveError, match="Could not reach Drive"):
        drive.client().list_pdfs("handouts")
    with pytest.raises(DriveError, match="Could not reach Drive"):
        drive.client().check_folders()


# ---- downloading and PDF validation ---------------------------------------------------
def test_a_pdf_is_downloaded(drive, tmp_path):
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS101 - H.pdf", ["handout"])
    file = drive.client().list_pdfs("handouts")[0]
    saved = drive.client().download(file, tmp_path / "out" / "h.pdf", 1_000_000)
    assert saved.read_bytes().startswith(b"%PDF-")
    assert not list((tmp_path / "out").glob("*.part"))


def test_downloads_that_are_not_pdfs_are_refused_and_leave_nothing_behind(
    drive, tmp_path
):
    drive.add("handouts", "fake1aaaaaaa", "CS101 - fake.pdf", b"<html>not a pdf</html>")
    file = drive.client().list_pdfs("handouts")[0]
    with pytest.raises(DriveError, match="not a valid PDF"):
        drive.client().download(file, tmp_path / "out" / "f.pdf", 1_000_000)
    assert list((tmp_path / "out").iterdir()) == []


def test_oversized_files_are_refused(drive, tmp_path):
    drive.add("handouts", "big1aaaaaaaa", "CS101 - big.pdf", b"%PDF-" + b"0" * 5000)
    client = drive.client()
    listed = client.list_pdfs("handouts")[0]
    with pytest.raises(DriveError, match="larger than"):  # size known up front
        client.download(listed, tmp_path / "a.pdf", 1000)
    unknown_size = DriveFile(
        listed.id, listed.name, None
    )  # size not reported: caught while streaming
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


# ---- importing into the library + access control ---------------------------------------
def run_sync(stack, drive, groups, **kwargs):
    return sync_drive(
        client=drive.client(),
        categories=sorted(MATERIAL_TYPES),
        group_ids=groups,
        session_factory=stack.sessions,
        store=stack.store,
        embedder=stack.embedder,
        settings=stack.settings,
        **kwargs,
    )


def ready_stack():
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    return stack


def test_files_are_imported_with_category_book_code_and_group_access(drive):
    stack = ready_stack()
    drive.add_pdf(
        "handouts", "h1aaaaaaaaaa", "CS101 - Lecture 1.pdf", ["Cells are alive."]
    )
    drive.add_pdf(
        "midterm_files",
        "m1aaaaaaaaaa",
        "CS101 - Midterm 2024.pdf",
        ["Midterm questions."],
    )
    drive.add_pdf("assignments", "a1aaaaaaaaaa", "MTH202 Sheet 1.pdf", ["Solve these."])
    report = run_sync(stack, drive, [GROUP])
    assert len(report.imported) == 3 and report.failed == [] and report.skipped == []
    with session_scope(stack.sessions) as session:
        rows = {m.drive_file_id: m for m in session.scalars(select(Material))}
        assert rows["h1aaaaaaaaaa"].material_type == "handouts"
        assert (rows["h1aaaaaaaaaa"].book_code, rows["h1aaaaaaaaaa"].title) == (
            "CS101",
            "Lecture 1",
        )
        assert rows["m1aaaaaaaaaa"].material_type == "midterm_files"
        assert (rows["a1aaaaaaaaaa"].material_type, rows["a1aaaaaaaaaa"].book_code) == (
            "assignments",
            "MTH202",
        )
        mapped = set(session.execute(select(MaterialGroup.group_id)).scalars())
        assert mapped == {GROUP}
    stack.send("!handouts cs101")  # and the existing command path serves it
    assert [d[2] for d in stack.adapter.documents] == ["Lecture 1.pdf"]


def test_unauthorised_groups_cannot_get_drive_files(drive):
    stack = ready_stack()
    stack.adapter.groups[GROUP_B] = {**stack.adapter.groups[GROUP], "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.adapter.sent.clear()
    drive.add_pdf(
        "handouts", "h1aaaaaaaaaa", "CS101 - Lecture 1.pdf", ["Private to one group."]
    )
    run_sync(stack, drive, [GROUP])  # only GROUP is allowed
    stack.send("!handouts CS101", chat_id=GROUP_B)
    assert stack.adapter.documents == []
    assert "couldn't find" in stack.replies[-1]
    stack.send("!notes CS101", chat_id=GROUP_B)
    stack.send("1", chat_id=GROUP_B)
    assert stack.adapter.documents == []


def test_the_sync_is_safe_to_repeat_and_reports_problem_files(drive):
    stack = ready_stack()
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS101 - Lecture 1.pdf", ["Cells."])
    drive.add_pdf("handouts", "h2aaaaaaaaaa", "Lecture without code.pdf", ["No code."])
    drive.add("handouts", "h3aaaaaaaaaa", "CS101 - broken.pdf", b"not really a pdf")
    first = run_sync(stack, drive, [GROUP])
    assert len(first.imported) == 1
    assert [name for name, _ in first.skipped] == ["Lecture without code.pdf"]
    assert [name for name, _ in first.failed] == ["CS101 - broken.pdf"]
    second = run_sync(stack, drive, [GROUP])
    assert second.imported == []
    assert ("CS101 - Lecture 1.pdf", "already imported") in second.skipped
    with session_scope(stack.sessions) as session:
        assert len(list(session.scalars(select(Material)))) == 1


def test_a_dry_run_changes_nothing(drive):
    stack = ready_stack()
    drive.add_pdf("handouts", "h1aaaaaaaaaa", "CS101 - Lecture 1.pdf", ["Cells."])
    report = run_sync(stack, drive, [GROUP], dry_run=True)
    assert len(report.imported) == 1 and "would import" in report.imported[0]
    with session_scope(stack.sessions) as session:
        assert list(session.scalars(select(Material))) == []
    assert stack.store.count() == 0


def test_drive_outages_are_reported_not_hidden(drive):
    stack = ready_stack()
    drive.status = 500
    report = run_sync(stack, drive, [GROUP])
    assert report.imported == [] and len(report.failed) == 4  # one per category
    assert all("500" in reason for _, reason in report.failed)


def test_the_sync_refuses_unknown_categories(drive):
    stack = ready_stack()
    with pytest.raises(ValueError, match="Unknown categories"):
        sync_drive(
            client=drive.client(),
            categories=["notes"],
            group_ids=[GROUP],
            session_factory=stack.sessions,
            store=stack.store,
            embedder=stack.embedder,
            settings=stack.settings,
        )


def test_the_same_pdf_in_drive_twice_is_stored_once(drive):
    stack = ready_stack()
    pdf = make_pdf(drive.tmp / "same.pdf", ["Identical content."]).read_bytes()
    drive.add("handouts", "d1aaaaaaaaaa", "CS101 - A.pdf", pdf)
    drive.add("handouts", "d2aaaaaaaaaa", "CS101 - B.pdf", pdf)
    report = run_sync(stack, drive, [GROUP])
    assert len(report.imported) == 1 and report.duplicates == ["CS101 - B.pdf"]


def test_no_credentials_ever_appear_in_the_config_text():
    text = json.dumps(Settings(_env_file=None).model_dump(mode="json"), default=str)
    assert "BEGIN PRIVATE KEY" not in text


def test_a_pasted_drive_link_is_accepted_as_a_folder_id(tmp_path):
    key = tmp_path / "key.json"
    key.write_text("{}")
    link = "https://drive.google.com/drive/folders/1AbC_defGHI-jkLMNopq?usp=drive_link"
    assert clean_folder_id(link) == "1AbC_defGHI-jkLMNopq"
    assert clean_folder_id("  1AbC_defGHI-jkLMNopq  ") == "1AbC_defGHI-jkLMNopq"
    assert (
        clean_folder_id("https://drive.google.com/file/d/xyz/view") != "xyz"
    )  # not a folder link
    settings = Settings(
        _env_file=None,
        google_service_account_file=str(key),
        drive_handouts_folder_id=link,
        drive_midterm_folder_id=FOLDERS["midterm_files"],
        drive_final_term_folder_id=FOLDERS["final_term_files"],
        drive_assignments_folder_id=FOLDERS["assignments"],
    )
    assert folder_ids_from_settings(settings)["handouts"] == "1AbC_defGHI-jkLMNopq"
    assert config_problems(settings) == []
    bad = settings.model_copy(
        update={"drive_handouts_folder_id": "https://drive.google.com/file/d/xyz/view"}
    )
    assert any("DRIVE_HANDOUTS_FOLDER_ID" in p for p in config_problems(bad))