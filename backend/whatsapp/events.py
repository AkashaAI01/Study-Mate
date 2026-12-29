from pydantic import BaseModel, Field


class IncomingEvent(BaseModel):
    """One normalized event sent by the WhatsApp adapter.

    Extra fields the adapter may send are ignored, so the adapter can
    be extended without breaking the backend.
    """

    event_type: str
    chat_id: str
    is_group: bool = False
    provider_message_id: str | None = None
    sender_id: str | None = None
    sender_alt_id: str | None = None
    raw_participant: str | None = None
    message_type: str = "text"
    text: str | None = Field(default=None, max_length=20000)
    mentioned_ids: list[str] = Field(default_factory=list, max_length=100)
    quoted_sender_id: str | None = None
    quoted_message_id: str | None = None
    quoted_text: str | None = Field(default=None, max_length=2000)
    quoted_type: str | None = None
    quoted_filename: str | None = Field(default=None, max_length=300)
    quoted_full_text: str | None = Field(default=None, max_length=20000)  # only for !solve
    media_filename: str | None = Field(default=None, max_length=300)
    sender_name: str | None = Field(default=None, max_length=200)  # WhatsApp profile name
    media_mimetype: str | None = None
    media_size: int | None = None  # bytes, as reported by WhatsApp
    media_seconds: int | None = None  # audio / video length
    media_animated: bool = False  # animated sticker or GIF
    is_voice_note: bool = False  # a recorded voice message, not an audio file
    timestamp: int | None = None
    actor_id: str | None = None
    action: str | None = None
    participants: list[str] = Field(default_factory=list, max_length=500)


def jid_user(jid: str | None) -> str:
    """'923001234567:12@s.whatsapp.net' -> '923001234567' (no device, no server)."""
    if not jid:
        return ""
    return jid.split("@")[0].split(":")[0]