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
        self.deleted: list[tuple[str, str, str | None]] = []
        self.groups = groups or {}
        self._bot_ids = bot_ids or []
        self.fail = fail

    def send_text(
        self, chat_id: str, text: str, mentions: list[str] | None = None
    ) -> str | None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.sent.append((chat_id, text))
        self.sent_mentions.append(mentions or [])
        return f"FAKE{len(self.sent)}"

    def delete_message(
        self, chat_id: str, message_id: str, participant: str | None = None
    ) -> None:
        if self.fail:
            raise AdapterError("fake adapter failure")
        self.deleted.append((chat_id, message_id, participant))

    def group_info(self, chat_id: str) -> dict:
        if chat_id not in self.groups:
            raise AdapterError("fake adapter: unknown group")
        return self.groups[chat_id]

    def bot_ids(self) -> list[str]:
        return list(self._bot_ids)
