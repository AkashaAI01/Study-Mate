import base64
import binascii
import time

import httpx

from backend.whatsapp.adapter import AdapterError, Button, MediaFile, WhatsAppAdapter

BOT_IDS_CACHE_SECONDS = 60
SEND_DOCUMENT_TIMEOUT = 300  # a 60 MB file takes a while to upload to WhatsApp


class BaileysAdapter(WhatsAppAdapter):
    """Talks to the Node adapter's local action API (adapters/baileys)."""

    def __init__(self, base_url: str, secret: str, timeout: float = 30):
        self._base_url = base_url.rstrip("/")
        self._headers = {"X-Adapter-Secret": secret}
        self._timeout = timeout
        self._bot_ids: list[str] = []
        self._bot_ids_at = 0.0

    def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        timeout: float | None = None,
    ) -> dict:
        try:
            response = httpx.request(
                method,
                self._base_url + path,
                headers=self._headers,
                json=body,
                timeout=timeout or self._timeout,
            )
        except httpx.HTTPError as err:
            raise AdapterError(
                f"cannot reach the adapter ({type(err).__name__})"
            ) from err
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code != 200:
            raise AdapterError(
                f"adapter said {response.status_code}: {data.get('error', 'unknown')}"
            )
        return data

    def send_text(
        self,
        chat_id: str,
        text: str,
        mentions: list[str] | None = None,
        hidden_mentions: list[str] | None = None,
    ) -> str | None:
        body: dict = {"chat_id": chat_id, "text": text}
        if mentions:
            body["mentions"] = mentions
        if hidden_mentions:
            body["hidden_mentions"] = hidden_mentions
        return self._request("POST", "/action/send_text", body).get("message_id")

    def send_document(
        self, chat_id: str, file_path: str, file_name: str, caption: str | None = None
    ) -> str | None:
        body: dict = {
            "chat_id": chat_id,
            "file_path": file_path,
            "file_name": file_name,
        }
        if caption:
            body["caption"] = caption
        return self._request(
            "POST", "/action/send_document", body, timeout=SEND_DOCUMENT_TIMEOUT
        ).get("message_id")

    def react(
        self,
        chat_id: str,
        message_id: str,
        emoji: str,
        participant: str | None = None,
    ) -> None:
        body: dict = {"chat_id": chat_id, "message_id": message_id, "emoji": emoji}
        if participant:
            body["participant"] = participant
        self._request("POST", "/action/react", body)

    def send_buttons(
        self,
        chat_id: str,
        text: str,
        buttons: list[Button],
        footer: str | None = None,
    ) -> str | None:
        body: dict = {
            "chat_id": chat_id,
            "text": text,
            "buttons": [{"id": b.id, "text": b.text} for b in buttons],
        }
        if footer:
            body["footer"] = footer
        return self._request("POST", "/action/send_buttons", body).get("message_id")

    def delete_message(
        self, chat_id: str, message_id: str, participant: str | None = None
    ) -> None:
        body: dict = {"chat_id": chat_id, "message_id": message_id}
        if participant:
            body["participant"] = participant
        self._request("POST", "/action/delete", body)

    def remove_member(self, chat_id: str, member_id: str) -> list[dict]:
        body = {"chat_id": chat_id, "member_id": member_id}
        return self._request("POST", "/action/remove", body).get("results", [])

    def add_member(self, chat_id: str, number: str) -> list[dict]:
        body = {"chat_id": chat_id, "number": number}
        return self._request("POST", "/action/add", body).get("results", [])

    def set_group_closed(self, chat_id: str, closed: bool) -> None:
        self._request(
            "POST", "/action/group_settings", {"chat_id": chat_id, "closed": closed}
        )

    def group_info(self, chat_id: str) -> dict:
        return self._request("POST", "/action/group_info", {"chat_id": chat_id})

    def download_media(self, chat_id: str, message_id: str, max_bytes: int) -> MediaFile:
        body = {"chat_id": chat_id, "message_id": message_id, "max_bytes": max_bytes}
        result = self._request("POST", "/action/download_media", body)
        try:
            data = base64.b64decode(result["data_base64"], validate=True)
        except (KeyError, TypeError, binascii.Error) as err:
            raise AdapterError("the adapter sent unreadable media") from err
        if len(data) > max_bytes:
            raise AdapterError("the media is larger than allowed")
        return MediaFile(data, str(result.get("mimetype") or ""))

    def bot_ids(self) -> list[str]:
        """The bot's IDs, cached for a minute so we do not ask on every message."""
        if (
            self._bot_ids
            and time.monotonic() - self._bot_ids_at < BOT_IDS_CACHE_SECONDS
        ):
            return self._bot_ids
        ids = self._request("GET", "/state").get("bot_ids", [])
        if ids:
            self._bot_ids, self._bot_ids_at = ids, time.monotonic()
        return ids