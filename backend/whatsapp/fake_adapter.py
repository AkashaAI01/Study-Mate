from backend.whatsapp.adapter import AdapterError, Button, MediaFile, WhatsAppAdapter


class FakeAdapter(WhatsAppAdapter):
    """An in-memory adapter for tests and the chat simulator. It never touches WhatsApp."""

    def __init__(
        self,
        bot_ids: list[str] | None = None,
        fail: bool = False,
        groups: dict[str, dict] | None = None,
    ):
        self.sent: list[tuple[str, str]] = []
        self.sent_mentions: list[list[str]] = []
        self.sent_hidden_mentions: list[list[str]] = []
        # (chat_id, message_id) -> (bytes, mimetype): what download_media can "download"
        self.media: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.media_requests: list[tuple[str, str]] = []
        self.deleted: list[tuple[str, str, str | None]] = []
        self.documents: list[tuple[str, str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.added: list[tuple[str, str]] = []
        self.closed_calls: list[tuple[str, bool]] = []
        # (chat_id, message_id, emoji) of every reaction; (chat_id, text, buttons) of
        # every message with buttons (its text is also in `sent`, like any message)
        self.reactions: list[tuple[str, str, str]] = []
        self.button_messages: list[tuple[str, str, list[Button]]] = []
        self.buttons_enabled = True  # False: like an adapter whose ADAPTER_ALLOW lacks it
        self.remove_status = "200"
        self.add_status = "200"
        self.groups = groups or {}
        self._bot_ids = bot_ids or []
        self.fail = fail

    def send_text(
        self,
        chat_id: str,
        text: str,
        mentions: list[str] | None = None,
        hidden_mentions: list[str] | None = None,
    ) -> str | None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.sent.append((chat_id, text))
        self.sent_mentions.append(mentions or [])
        self.sent_hidden_mentions.append(hidden_mentions or [])
        return f"FAKE{len(self.sent)}"

    def send_document(
        self, chat_id: str, file_path: str, file_name: str, caption: str | None = None
    ) -> str | None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.documents.append((chat_id, file_path, file_name))
        return f"FAKEDOC{len(self.documents)}"

    def react(
        self,
        chat_id: str,
        message_id: str,
        emoji: str,
        participant: str | None = None,
    ) -> None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.reactions.append((chat_id, message_id, emoji))

    def send_buttons(
        self,
        chat_id: str,
        text: str,
        buttons: list[Button],
        footer: str | None = None,
    ) -> str | None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        if not self.buttons_enabled:
            raise AdapterError("adapter said 403: action_disabled")
        self.sent.append((chat_id, text))
        self.sent_mentions.append([])
        self.sent_hidden_mentions.append([])
        self.button_messages.append((chat_id, text, list(buttons)))
        return f"FAKE{len(self.sent)}"

    def delete_message(
        self, chat_id: str, message_id: str, participant: str | None = None
    ) -> None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.deleted.append((chat_id, message_id, participant))

    def remove_member(self, chat_id: str, member_id: str) -> list[dict]:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.removed.append((chat_id, member_id))
        return [{"status": self.remove_status, "jid": member_id}]

    def add_member(self, chat_id: str, number: str) -> list[dict]:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.added.append((chat_id, number))
        return [{"status": self.add_status, "jid": f"{number}@s.whatsapp.net"}]

    def set_group_closed(self, chat_id: str, closed: bool) -> None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.closed_calls.append((chat_id, closed))

    def group_info(self, chat_id: str) -> dict:
        if chat_id not in self.groups:
            raise AdapterError("fake adapter: unknown group")
        return self.groups[chat_id]

    def download_media(self, chat_id: str, message_id: str, max_bytes: int) -> MediaFile:
        self.media_requests.append((chat_id, message_id))
        if self.fail:
            raise AdapterError("fake adapter failure")
        found = self.media.get((chat_id, message_id))
        if found is None:
            raise AdapterError("adapter said 404: media_not_found")
        data, mimetype = found
        if len(data) > max_bytes:
            raise AdapterError("adapter said 413: too_large")
        return MediaFile(data, mimetype)

    def bot_ids(self) -> list[str]:
        return list(self._bot_ids)