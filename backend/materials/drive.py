"""Read-only Google Drive access for study materials, using a Google Service Account.

Safety rules built into this file:
* The service-account JSON key is never printed or logged, and is read only by Google's
  own library. Only its PATH comes from the configuration (keep it OUTSIDE the repository).
* Scope is `drive.readonly`: this code cannot create, change or delete anything in Drive.
* Folder IDs are checked against a strict pattern before they go into a Drive query.
* Downloads must be real PDFs and are capped in size.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from backend.materials.categories import MATERIAL_TYPES

DRIVE_API = "https://www.googleapis.com/drive/v3"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
FOLDER_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{10,100}")
MAX_LIST_PAGES = 20

# Which setting holds the Drive folder ID of each internal category.
FOLDER_SETTING = {
    "handouts": "drive_handouts_folder_id",
    "midterm_files": "drive_midterm_folder_id",
    "final_term_files": "drive_final_term_folder_id",
    "assignments": "drive_assignments_folder_id",
}
assert set(FOLDER_SETTING) == MATERIAL_TYPES


class DriveError(Exception):
    """Anything that goes wrong talking to Drive, in words that are safe to show."""


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    size: int | None = None


_FOLDER_URL = re.compile(r"/folders/([A-Za-z0-9_-]+)")


def clean_folder_id(value: str) -> str:
    """Accept either the bare folder ID or the whole Drive link
    (https://drive.google.com/drive/folders/<ID>?usp=...) and return just the ID."""
    value = value.strip()
    if value.startswith(("http://", "https://")):
        match = _FOLDER_URL.search(value)
        if match:
            return match.group(1)
    return value


def folder_ids_from_settings(settings) -> dict[str, str]:
    """The configured folder ID of each category (categories with no ID are left out)."""
    found = {}
    for category, attribute in FOLDER_SETTING.items():
        value = clean_folder_id(getattr(settings, attribute, "") or "")
        if value:
            found[category] = value
    return found


def config_problems(settings) -> list[str]:
    """Everything still missing or malformed in the Drive configuration, as plain
    sentences. An empty list means the configuration LOOKS complete; it does not
    prove that Drive is reachable."""
    problems = []
    key_path = (getattr(settings, "google_service_account_file", "") or "").strip()
    if not key_path:
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE is not set.")
    elif not Path(key_path).is_file():
        problems.append(
            "GOOGLE_SERVICE_ACCOUNT_FILE does not point to an existing file."
        )
    ids = folder_ids_from_settings(settings)
    for category, attribute in FOLDER_SETTING.items():
        if category not in ids:
            problems.append(f"{attribute.upper()} is not set.")
        elif not FOLDER_ID_PATTERN.fullmatch(ids[category]):
            problems.append(
                f"{attribute.upper()} does not look like a Drive folder ID."
            )
    return problems


def _service_account_token_provider(key_path: str) -> Callable[[], str]:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
    except ImportError as err:
        raise DriveError(
            "The Google auth library is missing. Run: pip install google-auth requests"
        ) from err
    try:
        credentials = service_account.Credentials.from_service_account_file(
            key_path, scopes=[SCOPE]
        )
    except Exception as err:  # never include the message: it could echo file content
        raise DriveError(
            f"The service account key file could not be read ({type(err).__name__})."
        ) from err

    def token() -> str:
        if not credentials.valid:
            try:
                credentials.refresh(Request())
            except Exception as err:
                raise DriveError(
                    f"Google rejected the service account ({type(err).__name__})."
                ) from err
        return credentials.token

    return token


class DriveClient:
    def __init__(
        self,
        folder_ids: dict[str, str],
        token_provider: Callable[[], str],
        http: httpx.Client | None = None,
    ):
        for category, folder_id in folder_ids.items():
            if category not in MATERIAL_TYPES:
                raise DriveError(f"Unknown category: {category}")
            if not FOLDER_ID_PATTERN.fullmatch(folder_id):
                raise DriveError(f"The folder ID for {category} is not valid.")
        self._folders = dict(folder_ids)
        self._token = token_provider
        self._http = http or httpx.Client(timeout=30, follow_redirects=True)

    @classmethod
    def from_settings(cls, settings) -> "DriveClient":
        problems = config_problems(settings)
        if problems:
            raise DriveError("Drive is not configured: " + " ".join(problems))
        return cls(
            folder_ids_from_settings(settings),
            _service_account_token_provider(settings.google_service_account_file),
        )

    # -- helpers -----------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}"}

    @staticmethod
    def _explain(response: httpx.Response) -> str:
        try:
            detail = response.json()["error"]["message"]
        except Exception:
            detail = response.reason_phrase
        return f"Drive answered {response.status_code}: {str(detail)[:200]}"

    def _folder(self, category: str) -> str:
        folder_id = self._folders.get(category)
        if not folder_id:
            raise DriveError(f"No Drive folder is configured for {category}.")
        return folder_id

    # -- public API ------------------------------------------------------
    def list_pdfs(self, category: str) -> list[DriveFile]:
        """The PDFs directly inside this category's folder."""
        folder_id = self._folder(category)
        query = (
            f"'{folder_id}' in parents and mimeType='application/pdf' and trashed=false"
        )
        files: list[DriveFile] = []
        page_token = None
        for _ in range(MAX_LIST_PAGES):
            params = {
                "q": query,
                "fields": "nextPageToken, files(id, name, size)",
                "pageSize": "100",
                "orderBy": "name",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            try:
                response = self._http.get(
                    f"{DRIVE_API}/files", params=params, headers=self._headers()
                )
            except httpx.HTTPError as err:
                raise DriveError(
                    f"Could not reach Drive ({type(err).__name__})."
                ) from err
            if response.status_code != 200:
                raise DriveError(self._explain(response))
            data = response.json()
            for item in data.get("files", []):
                size = (
                    int(item["size"]) if str(item.get("size", "")).isdigit() else None
                )
                files.append(DriveFile(item["id"], item["name"], size))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return files

    def check_folders(self) -> dict[str, str]:
        """Prove each configured ID is a readable FOLDER. Returns {category: folder name}."""
        names = {}
        for category, folder_id in self._folders.items():
            try:
                response = self._http.get(
                    f"{DRIVE_API}/files/{folder_id}",
                    params={"fields": "id,name,mimeType", "supportsAllDrives": "true"},
                    headers=self._headers(),
                )
            except httpx.HTTPError as err:
                raise DriveError(
                    f"Could not reach Drive ({type(err).__name__})."
                ) from err
            if response.status_code != 200:
                raise DriveError(f"{category}: {self._explain(response)}")
            data = response.json()
            if data.get("mimeType") != FOLDER_MIME:
                raise DriveError(f"{category}: the configured ID is not a folder.")
            names[category] = data.get("name", "")
        return names

    def download(self, file: DriveFile, destination: Path, max_bytes: int) -> Path:
        """Download one PDF to `destination`. Raises DriveError (and leaves no partial file)
        if it is too large, the download fails, or the bytes are not a PDF."""
        if not FOLDER_ID_PATTERN.fullmatch(file.id):
            raise DriveError("The Drive file ID is not valid.")
        if file.size is not None and file.size > max_bytes:
            raise DriveError(f"'{file.name}' is larger than the allowed size.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_suffix(destination.suffix + ".part")
        try:
            with self._http.stream(
                "GET",
                f"{DRIVE_API}/files/{file.id}",
                params={"alt": "media", "supportsAllDrives": "true"},
                headers=self._headers(),
            ) as response:
                if response.status_code != 200:
                    response.read()
                    raise DriveError(self._explain(response))
                written = 0
                with partial.open("wb") as handle:
                    for block in response.iter_bytes(64 * 1024):
                        written += len(block)
                        if written > max_bytes:
                            raise DriveError(
                                f"'{file.name}' is larger than the allowed size."
                            )
                        handle.write(block)
            with partial.open("rb") as handle:
                if handle.read(5) != b"%PDF-":
                    raise DriveError(f"'{file.name}' is not a valid PDF.")
            partial.replace(destination)
            return destination
        except httpx.HTTPError as err:
            raise DriveError(f"Download failed ({type(err).__name__}).") from err
        finally:
            partial.unlink(missing_ok=True)