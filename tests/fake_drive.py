"""A FAKE Google Drive for tests (served through httpx.MockTransport). No real network."""

import httpx

from backend.materials.drive import DriveClient
from tests.helpers import make_pdf

SECRET = "SECRET-TOKEN-VALUE"
API_KEY = "SECRET-API-KEY-VALUE"
FOLDER_MIME = "application/vnd.google-apps.folder"

ROOT_ID = "rootStudyMaterials01"
NOTES_ID = "folderNotes00000001"
# category -> the id of its folder in the fake tree (Study Materials/Notes/Handouts, ...)
FOLDERS = {
    "handouts": "folderHandouts000001",
    "midterm_files": "folderMidterm0000002",
    "final_term_files": "folderFinalTerm000003",
    "assignments": "folderAssignments00004",
}
TREE = {  # id -> (name, parent)
    ROOT_ID: ("Study Materials", None),
    NOTES_ID: ("Notes", ROOT_ID),
    FOLDERS["handouts"]: ("Handouts", NOTES_ID),
    FOLDERS["midterm_files"]: ("Midterm Files", NOTES_ID),
    FOLDERS["final_term_files"]: ("Final Term Files", NOTES_ID),
    FOLDERS["assignments"]: ("Assignments", ROOT_ID),
}


class FakeDrive:
    def __init__(self, tmp_path, require="token"):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.tmp = tmp_path
        self.require = require  # "token" (service account) or "key" (API key)
        self.files = {folder: [] for folder in FOLDERS.values()}  # folder -> [(id, name, bytes, modified)]
        self.status = None  # force an error status
        self.explode = False  # simulate a network failure
        self.queries = []
        self.requests = []  # every request, for assertions
        self.list_calls = 0
        self.download_calls = 0

    def add(self, category, file_id, name, content, modified="2026-01-01T00:00:00Z"):
        self.files[FOLDERS[category]].append((file_id, name, content, modified))

    def add_pdf(self, category, file_id, name, pages, modified="2026-01-01T00:00:00Z"):
        pdf = make_pdf(self.tmp / f"{file_id}.pdf", pages)
        self.add(category, file_id, name, pdf.read_bytes(), modified)

    def handler(self, request):
        if self.explode:
            raise httpx.ConnectError("no network")
        self.requests.append(request)
        params = dict(request.url.params)
        if self.status:
            return httpx.Response(self.status, json={"error": {"message": "forced failure"}})
        authorised = (
            request.headers.get("authorization") == f"Bearer {SECRET}"
            if self.require == "token"
            else params.get("key") == API_KEY
        )
        if not authorised:
            return httpx.Response(401, json={"error": {"message": "login required"}})
        path = request.url.path
        if path == "/drive/v3/files":
            query = params["q"]
            self.queries.append(query)
            parent = query.split("'")[1]
            if f"mimeType='{FOLDER_MIME}'" in query:  # find a sub-folder by name
                name = query.split("name='")[1].split("'")[0]
                rows = [
                    {"id": i, "name": n}
                    for i, (n, p) in TREE.items()
                    if p == parent and n == name
                ]
                return httpx.Response(200, json={"files": rows})
            self.list_calls += 1
            assert "mimeType='application/pdf'" in query and "trashed=false" in query
            rows = [
                {"id": i, "name": n, "size": str(len(c)), "modifiedTime": m}
                for i, n, c, m in self.files.get(parent, [])
            ]
            return httpx.Response(200, json={"files": rows})
        file_id = path.rsplit("/", 1)[-1]
        if file_id in TREE and params.get("alt") != "media":
            kind = FOLDER_MIME
            if file_id == FOLDERS["assignments"] and getattr(self, "bad_folder", False):
                kind = "application/pdf"
            return httpx.Response(200, json={"id": file_id, "name": TREE[file_id][0], "mimeType": kind})
        for entries in self.files.values():
            for fid, _name, content, _m in entries:
                if fid == file_id and params.get("alt") == "media":
                    self.download_calls += 1
                    return httpx.Response(200, content=content)
        return httpx.Response(404, json={"error": {"message": "not found"}})

    def http(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def client(self, folders=None, root=ROOT_ID):
        """Default: only the root folder is known; the sub-folders are found by name."""
        if self.require == "key":
            return DriveClient(
                folders or {}, http=self.http(), api_key=API_KEY, root_folder_id=root
            )
        return DriveClient(
            folders or {}, lambda: SECRET, self.http(), root_folder_id=root
        )