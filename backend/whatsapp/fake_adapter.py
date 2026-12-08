from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter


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
        self.deleted: list[tuple[str, str, str | None]] = []
        self.documents: list[tuple[str, str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.added: list[tuple[str, str]] = []
        self.closed_calls: list[tuple[str, bool]] = []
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
        if chat_id in self.groups:
            self.groups[chat_id]["announce"] = closed

    def group_info(self, chat_id: str) -> dict:
        if chat_id not in self.groups:
            raise AdapterError("fake adapter: unknown group")
        return self.groups[chat_id]

    def bot_ids(self) -> list[str]:
        return list(self._bot_ids)