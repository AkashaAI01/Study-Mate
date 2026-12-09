from abc import ABC, abstractmethod
from dataclasses import dataclass


class AdapterError(Exception):
    """The adapter could not do what the backend asked."""


@dataclass(frozen=True)
class MediaFile:
    """A downloaded image, sticker or voice note, held in memory only."""

    data: bytes
    mimetype: str


class WhatsAppAdapter(ABC):
    """What the backend needs from any WhatsApp channel.

    The Baileys adapter, the FakeAdapter used in tests, and any future
    channel (official Cloud API, Telegram) all implement this.
    """

    @abstractmethod
    def send_text(
        self,
        chat_id: str,
        text: str,
        mentions: list[str] | None = None,
        hidden_mentions: list[str] | None = None,
    ) -> str | None:
        """Send a text message; return its message ID if known.

        `mentions` are people named in the text (@number). `hidden_mentions` notify
        people WITHOUT showing them anywhere in the text (used by !tagall)."""

    @abstractmethod
    def send_document(
        self, chat_id: str, file_path: str, file_name: str, caption: str | None = None
    ) -> str | None:
        """Send a PDF stored under storage/uploads into a chat."""

    @abstractmethod
    def delete_message(
        self, chat_id: str, message_id: str, participant: str | None = None
    ) -> None:
        """Delete a message from a chat (needs the bot to be a group admin)."""

    @abstractmethod
    def remove_member(self, chat_id: str, member_id: str) -> list[dict]:
        """Remove a member (needs the bot to be a group admin). Returns WhatsApp's status per person."""

    @abstractmethod
    def add_member(self, chat_id: str, number: str) -> list[dict]:
        """Add a member by phone number, digits only with country code. Returns the status per person."""

    @abstractmethod
    def set_group_closed(self, chat_id: str, closed: bool) -> None:
        """Close the group (only admins may write) or open it (everyone may write)."""

    @abstractmethod
    def group_info(self, chat_id: str) -> dict:
        """Group name, member list with admin flags, and whether the bot is an admin."""

    @abstractmethod
    def download_media(self, chat_id: str, message_id: str, max_bytes: int) -> MediaFile:
        """Fetch the image, sticker or voice note of a recent message. Raises
        AdapterError if it is gone, too large, or not downloadable."""

    @abstractmethod
    def bot_ids(self) -> list[str]:
        """The bot's own WhatsApp IDs (phone-number form and LID form)."""