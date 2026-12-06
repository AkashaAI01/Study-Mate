"""Read-only Google Drive access for study materials.

Two ways to sign in (the first one wins if both are set):
  * Service account (GOOGLE_SERVICE_ACCOUNT_FILE): works for private folders that you
    shared with the service account's e-mail address.
  * API key (DRIVE_API_KEY): simplest, but ONLY works for folders shared as
    "Anyone with the link can view".

Safety rules built into this file:
* The service-account JSON key and the API key are never printed or logged.
* Access is read-only: this code cannot create, change or delete anything in Drive.
* Folder IDs are checked against a strict pattern before they go into a Drive query.
* Downloads must be real PDFs and are capped in size.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from backend.materials.categories import DRIVE_PATHS, MATERIAL_TYPES

# httpx logs the full URL of every request at INFO level. In API-key mode the key is part
# of that URL, so keep those lines out of the logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

DRIVE_API = "https://www.googleapis.com/drive/v3"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
FOLDER_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{10,100}")
MAX_LIST_PAGES = 20

# Optional: a setting that holds the Drive folder ID of ONE category directly.
# If it is empty, the folder is found by name inside the root folder
# (Study Materials/Notes/Handouts, ...), see DRIVE_PATHS.
FOLDER_SETTING = {
    "handouts": "drive_handouts_folder_id",
    "midterm_files": "drive_midterm_folder_id",
    "final_term_files": "drive_final_term_folder_id",
    "assignments": "drive_assignments_folder_id",
}
assert set(FOLDER_SETTING) == MATERIAL_TYPES == set(DRIVE_PATHS)


class DriveError(Exception):
    """Anything that goes wrong talking to Drive, in words that are safe to show."""


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    size: int | None = None
    modified: str | None = None  # Drive's "modifiedTime": changes when the file is replaced


_FOLDER_URL = re.compile(r"/folders/([A-Za-z0-9_-]+)")


def clean_folder_id(value: str) -> str:
    """Accept either the bare folder ID or the whole Drive link
    (https://drive.google.com/drive/folders/<ID>?usp=...) and return just the ID."""
    value = (value or "").strip()
    if value.startswith(("http://", "https://")):
        match = _FOLDER_URL.search(value)
        if match:
            return match.group(1)
    return value


def folder_ids_from_settings(settings) -> dict[str, str]:
    """The category folders that were given directly (categories with no ID are left out)."""
    found = {}
    for category, attribute in FOLDER_SETTING.items():
        value = clean_folder_id(getattr(settings, attribute, "") or "")
        if value:
            found[category] = value
    return found


def _api_key(settings) -> str:
    """The API key as plain text ('' if none). It is a SecretStr in the settings."""
    value = getattr(settings, "drive_api_key", "") or ""
    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()
    return value.strip()


def root_folder_from_settings(settings) -> str:
    return clean_folder_id(getattr(settings, "drive_folder_id", "") or "")


def config_problems(settings) -> list[str]:
    """Everything still missing or malformed in the Drive configuration, as plain
    sentences. An empty list means the configuration LOOKS complete; it does not
    prove that Drive is reachable."""
    problems = []
    key_path = (getattr(settings, "google_service_account_file", "") or "").strip()
    api_key = _api_key(settings)
    if key_path and not Path(key_path).is_file():
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE does not point to an existing file.")
    elif not key_path and not api_key:
        problems.append(
            "Set GOOGLE_SERVICE_ACCOUNT_FILE (private folders) or DRIVE_API_KEY "
            "(folders shared with 'Anyone with the link')."
        )
    root = root_folder_from_settings(settings)
    explicit = folder_ids_from_settings(settings)
    if root and not FOLDER_ID_PATTERN.fullmatch(root):
        problems.append("DRIVE_FOLDER_ID does not look like a Drive folder ID.")
    if not root and set(explicit) != MATERIAL_TYPES:
        problems.append(
            "DRIVE_FOLDER_ID (your 'Study Materials' folder) is not set. "
            "Alternatively set all four category folder IDs."
        )
    for category, folder_id in explicit.items():
        if not FOLDER_ID_PATTERN.fullmatch(folder_id):
            problems.append(
                f"{FOLDER_SETTING[category].upper()} does not look like a Drive folder ID."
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
        folder_ids: dict[str, str] | None = None,
        token_provider: Callable[[], str] | None = None,
        http: httpx.Client | None = None,
        api_key: str = "",
        root_folder_id: str = "",
    ):
        folder_ids = folder_ids or {}
        for category, folder_id in folder_ids.items():
            if category not in MATERIAL_TYPES:
                raise DriveError(f"Unknown category: {category}")
            if not FOLDER_ID_PATTERN.fullmatch(folder_id):
                raise DriveError(f"The folder ID for {category} is not valid.")
        if root_folder_id and not FOLDER_ID_PATTERN.fullmatch(root_folder_id):
            raise DriveError("The root folder ID is not valid.")
        if token_provider is None and not api_key:
            raise DriveError("No Drive credentials: give a service account or an API key.")
        self._folders = dict(folder_ids)
        self._root = root_folder_id
        self._token = token_provider
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=30, follow_redirects=True)

    @classmethod
    def from_settings(cls, settings) -> "DriveClient":
        problems = config_problems(settings)
        if problems:
            raise DriveError("Drive is not configured: " + " ".join(problems))
        key_path = (settings.google_service_account_file or "").strip()
        api_key = ""
        if not key_path:
            api_key = _api_key(settings)
        return cls(
            folder_ids_from_settings(settings),
            _service_account_token_provider(key_path) if key_path else None,
            api_key=api_key,
            root_folder_id=root_folder_from_settings(settings),
        )

    # -- helpers -----------------------------------------------------------
    def _auth(self, params: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
        """(headers, params) with the credentials added. Never logged."""
        if self._token is not None:
            return {"Authorization": f"Bearer {self._token()}"}, params
        return {}, {**params, "key": self._api_key}

    @staticmethod
    def _explain(response: httpx.Response) -> str:
        try:
            detail = response.json()["error"]["message"]
        except Exception:
            detail = response.reason_phrase
        return f"Drive answered {response.status_code}: {str(detail)[:200]}"

    def _get_json(self, url: str, params: dict[str, str]) -> dict:
        headers, params = self._auth(params)
        try:
            response = self._http.get(url, params=params, headers=headers)
        except httpx.HTTPError as err:
            raise DriveError(f"Could not reach Drive ({type(err).__name__}).") from err
        if response.status_code != 200:
            raise DriveError(self._explain(response))
        return response.json()

    def _find_child_folder(self, parent_id: str, name: str) -> str | None:
        query = (
            f"'{parent_id}' in parents and mimeType='{FOLDER_MIME}' "
            f"and name='{name}' and trashed=false"
        )
        data = self._get_json(
            f"{DRIVE_API}/files",
            {
                "q": query,
                "fields": "files(id, name)",
                "pageSize": "10",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            },
        )
        files = data.get("files", [])
        return files[0]["id"] if files else None

    def _folder(self, category: str) -> str:
        """The folder ID of this category: given directly, or found by name inside the root."""
        folder_id = self._folders.get(category)
        if folder_id:
            return folder_id
        if not self._root:
            raise DriveError(f"No Drive folder is configured for {category}.")
        current = self._root
        for name in DRIVE_PATHS[category].split("/"):  # names come from our own constants
            found = self._find_child_folder(current, name)
            if found is None:
                raise DriveError(
                    f"The folder '{DRIVE_PATHS[category]}' was not found inside your "
                    "Study Materials folder (is it shared with the service account?)."
                )
            current = found
        self._folders[category] = current  # remember it
        return current

    # -- public API ------------------------------------------------------
    def list_pdfs(self, category: str) -> list[DriveFile]:
        """The PDFs directly inside this category's folder."""
        folder_id = self._folder(category)
        query = f"'{folder_id}' in parents and mimeType='application/pdf' and trashed=false"
        files: list[DriveFile] = []
        page_token = None
        for _ in range(MAX_LIST_PAGES):
            params = {
                "q": query,
                "fields": "nextPageToken, files(id, name, size, modifiedTime)",
                "pageSize": "100",
                "orderBy": "name",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            data = self._get_json(f"{DRIVE_API}/files", params)
            for item in data.get("files", []):
                size = int(item["size"]) if str(item.get("size", "")).isdigit() else None
                files.append(DriveFile(item["id"], item["name"], size, item.get("modifiedTime")))
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return files

    def check_folders(self) -> dict[str, str]:
        """Prove every category folder can be found and is a FOLDER. Returns {category: name}."""
        names = {}
        for category in sorted(MATERIAL_TYPES):
            folder_id = self._folder(category)
            data = self._get_json(
                f"{DRIVE_API}/files/{folder_id}",
                {"fields": "id,name,mimeType", "supportsAllDrives": "true"},
            )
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
        headers, params = self._auth({"alt": "media", "supportsAllDrives": "true"})
        try:
            with self._http.stream(
                "GET", f"{DRIVE_API}/files/{file.id}", params=params, headers=headers
            ) as response:
                if response.status_code != 200:
                    response.read()
                    raise DriveError(self._explain(response))
                written = 0
                with partial.open("wb") as handle:
                    for block in response.iter_bytes(64 * 1024):
                        written += len(block)
                        if written > max_bytes:
                            raise DriveError(f"'{file.name}' is larger than the allowed size.")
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