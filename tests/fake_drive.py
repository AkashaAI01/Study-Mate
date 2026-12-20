"""A FAKE Google Drive for tests (served through httpx.MockTransport). No real network."""

import hashlib
import mimetypes
import re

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
        self.tree = dict(TREE)  # id -> (name, parent); add_folder() grows it, a test may move folders
        self.links = {}  # folder -> [folder ids] that ALSO show up inside it (repeated IDs)
        self.page_size = None  # None: everything in one page; a number: that many items per page
        self.checksums = False  # True: files carry an md5Checksum, like binary files in real Drive
        self.fail_list_after = None  # raise a server error once this many list requests were made
        self.mimes = {}  # file id -> mimeType, for files that are not guessed from their name
        self.exports = []  # the mimeType asked for in every Google Docs / Sheets / Slides export
        self.status = None  # force an error status
        self.explode = False  # simulate a network failure
        self.queries = []
        self.requests = []  # every request, for assertions
        self.list_calls = 0
        self.download_calls = 0

    def add(self, category, file_id, name, content, modified="2026-01-01T00:00:00Z"):
        """`category` is a category name, or the ID of a folder made with add_folder()."""
        folder = FOLDERS.get(category, category)
        self.files.setdefault(folder, []).append((file_id, name, content, modified))

    def add_folder(self, parent, folder_id, name):
        """A folder inside a category folder (give the category name) or inside another folder
        (give its ID). Returns the new folder's ID."""
        self.tree[folder_id] = (name, FOLDERS.get(parent, parent))
        self.files.setdefault(folder_id, [])
        return folder_id

    def link_folder(self, parent, folder_id):
        """Make an existing folder also appear inside `parent` (the same ID shown twice)."""
        self.links.setdefault(FOLDERS.get(parent, parent), []).append(folder_id)

    def add_other(self, category, file_id, name, content=b"some content", mime=None):
        """A file of any format (Word, text, code, ...). `mime` overrides the guess from the name."""
        if mime:
            self.mimes[file_id] = mime
        self.add(category, file_id, name, content)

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
                    for i, (n, p) in self.tree.items()
                    if p == parent and n == name
                ]
                return httpx.Response(200, json={"files": rows})
            self.list_calls += 1
            if self.fail_list_after is not None and self.list_calls > self.fail_list_after:
                return httpx.Response(500, json={"error": {"message": "backend error"}})
            assert "trashed=false" in query and "in parents" in query
            rows = []
            for parent in re.findall(r"'([^']+)' in parents", query):  # one or more folders
                children = [(i, n) for i, (n, p) in self.tree.items() if p == parent]
                children += [(i, self.tree[i][0]) for i in self.links.get(parent, [])]
                for i, n in children:
                    rows.append(
                        {"id": i, "name": n, "mimeType": FOLDER_MIME, "parents": [parent]}
                    )
                for i, n, c, m in self.files.get(parent, []):
                    row = {
                        "id": i,
                        "name": n,
                        "size": str(len(c)),
                        "modifiedTime": m,
                        "parents": [parent],
                        "mimeType": self.mimes.get(i)
                        or mimetypes.guess_type(n)[0]
                        or "application/octet-stream",
                    }
                    if self.checksums:
                        row["md5Checksum"] = hashlib.md5(c).hexdigest()
                    rows.append(row)
            rows.sort(key=lambda row: row["name"])
            if not self.page_size:
                return httpx.Response(200, json={"files": rows})
            start = int(params.get("pageToken", "0"))
            page = {"files": rows[start : start + self.page_size]}
            if start + self.page_size < len(rows):
                page["nextPageToken"] = str(start + self.page_size)
            return httpx.Response(200, json=page)
        if path.endswith("/export"):  # a Google Doc, Sheet or Slide as an Office file
            self.exports.append(params.get("mimeType"))
            export_id = path.split("/")[-2]
            for entries in self.files.values():
                for fid, _name, content, _m in entries:
                    if fid == export_id:
                        self.download_calls += 1
                        return httpx.Response(200, content=content)
            return httpx.Response(404, json={"error": {"message": "not found"}})
        file_id = path.rsplit("/", 1)[-1]
        if file_id in self.tree and params.get("alt") != "media":
            kind = FOLDER_MIME
            if file_id == FOLDERS["assignments"] and getattr(self, "bad_folder", False):
                kind = "application/pdf"
            return httpx.Response(200, json={"id": file_id, "name": self.tree[file_id][0], "mimeType": kind})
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