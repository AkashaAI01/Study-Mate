"""What AK remembers of a chat, so it can follow a conversation.

Only while AI Chat is ON for a group. Rows are deleted after CHAT_RETENTION_DAYS and
each chat keeps at most CHAT_MAX_STORED_PER_CHAT. Media files themselves are never stored.
A row belongs to exactly one chat (a group, or the Owner's private chat), and every
lookup filters by chat_id: that is what keeps conversations from mixing.
"""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        # A message delivered twice (or handled by two threads) is stored once.
        UniqueConstraint("chat_id", "provider_message_id", name="uq_chat_message"),
        Index("ix_chat_messages_chat_time", "chat_id", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chat_id: Mapped[str] = mapped_column(String)
    provider_message_id: Mapped[str | None] = mapped_column(String, nullable=True)
    sender_key: Mapped[str] = mapped_column(String, default="")  # stable member key
    sender_name: Mapped[str] = mapped_column(String, default="")
    sender_role: Mapped[str] = mapped_column(String, default="member")  # owner/admin/member/ai
    is_ai: Mapped[bool] = mapped_column(Boolean, default=False)
    message_type: Mapped[str] = mapped_column(String, default="text")
    text: Mapped[str] = mapped_column(Text, default="")
    quoted_message_id: Mapped[str] = mapped_column(String, default="")
    quoted_sender_key: Mapped[str] = mapped_column(String, default="")
    quoted_text: Mapped[str] = mapped_column(Text, default="")
    media_summary: Mapped[str] = mapped_column(Text, default="")  # cached description / transcript
    media_mimetype: Mapped[str] = mapped_column(String, default="")
    media_size: Mapped[int] = mapped_column(Integer, default=0)
    media_seconds: Mapped[int] = mapped_column(Integer, default=0)
    media_animated: Mapped[bool] = mapped_column(Boolean, default=False)
    is_voice_note: Mapped[bool] = mapped_column(Boolean, default=False)
    timestamp: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MemberName(Base):
    """The WhatsApp profile name a member showed in a chat (names are kept per chat)."""

    __tablename__ = "member_names"

    chat_id: Mapped[str] = mapped_column(String, primary_key=True)
    sender_key: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)