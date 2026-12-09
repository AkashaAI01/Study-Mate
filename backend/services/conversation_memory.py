"""AK's memory of a chat: who said what, and when.

Every method takes a chat_id and only touches that chat's rows, so one group's
conversation can never appear in another's, and the Owner's private chat is its own
chat. Only text and short placeholders ("[image] caption") are stored, never media.
"""

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models.message import ChatMessage, MemberName

logger = logging.getLogger(__name__)

MAX_STORED_TEXT = 2000
MAX_QUOTED_TEXT = 500
MAX_NAME = 60
NAME_RETENTION_DAYS = 90


@dataclass(frozen=True)
class Remembered:
    id: int
    provider_message_id: str | None
    sender_key: str
    sender_name: str
    sender_role: str
    is_ai: bool
    message_type: str
    text: str
    quoted_message_id: str
    quoted_text: str
    media_summary: str
    media_mimetype: str
    media_size: int
    media_seconds: int
    media_animated: bool
    is_voice_note: bool
    timestamp: int


def _clean(text: str | None, limit: int) -> str:
    """One line of text (names): whitespace squeezed, cut to `limit`."""
    return " ".join((text or "").split())[:limit]


def _to_remembered(row: ChatMessage) -> Remembered:
    return Remembered(
        row.id,
        row.provider_message_id,
        row.sender_key,
        row.sender_name,
        row.sender_role,
        bool(row.is_ai),
        row.message_type,
        row.text,
        row.quoted_message_id,
        row.quoted_text,
        row.media_summary,
        row.media_mimetype or "",
        row.media_size or 0,
        row.media_seconds or 0,
        bool(row.media_animated),
        bool(row.is_voice_note),
        row.timestamp,
    )


class ConversationMemory:
    def __init__(self, max_per_chat: int = 200, retention_days: int = 7):
        self._max_per_chat = max_per_chat
        self._retention_days = retention_days

    # -- writing ---------------------------------------------------------------
    def record(
        self,
        session: Session,
        *,
        chat_id: str,
        provider_message_id: str | None,
        sender_key: str,
        sender_name: str | None,
        sender_role: str,
        message_type: str,
        text: str,
        is_ai: bool = False,
        quoted_message_id: str | None = None,
        quoted_sender_key: str | None = None,
        quoted_text: str | None = None,
        media_mimetype: str | None = None,
        media_size: int | None = None,
        media_seconds: int | None = None,
        media_animated: bool = False,
        is_voice_note: bool = False,
        timestamp: int | None = None,
    ) -> bool:
        """Store one message. Returns False if this message was already stored."""
        row = ChatMessage(
            chat_id=chat_id,
            provider_message_id=provider_message_id,
            sender_key=sender_key,
            sender_name=_clean(sender_name, MAX_NAME),
            sender_role=sender_role,
            is_ai=is_ai,
            message_type=message_type,
            text=(text or "")[:MAX_STORED_TEXT],
            quoted_message_id=quoted_message_id or "",
            quoted_sender_key=quoted_sender_key or "",
            quoted_text=(quoted_text or "")[:MAX_QUOTED_TEXT],
            media_mimetype=(media_mimetype or "")[:100],
            media_size=media_size or 0,
            media_seconds=media_seconds or 0,
            media_animated=media_animated,
            is_voice_note=is_voice_note,
            timestamp=timestamp or int(time.time()),
        )
        try:
            with session.begin_nested():  # a duplicate only undoes this one insert
                session.add(row)
                session.flush()
        except IntegrityError:
            return False
        if sender_name and not is_ai:
            self.remember_name(session, chat_id, sender_key, sender_name)
        return True

    def remember_name(
        self, session: Session, chat_id: str, sender_key: str, name: str
    ) -> None:
        name = _clean(name, MAX_NAME)
        if not name or not sender_key:
            return
        row = session.get(MemberName, (chat_id, sender_key))
        if row is None:
            session.add(MemberName(chat_id=chat_id, sender_key=sender_key, name=name))
        else:
            row.name = name
            row.updated_at = datetime.now(UTC)

    def set_media_summary(
        self, session: Session, chat_id: str, provider_message_id: str, summary: str
    ) -> None:
        row = session.scalar(
            select(ChatMessage).where(
                ChatMessage.chat_id == chat_id,
                ChatMessage.provider_message_id == provider_message_id,
            )
        )
        if row is not None:
            row.media_summary = summary[:MAX_STORED_TEXT]

    # -- reading -----------------------------------------------------------------
    def name_of(self, session: Session, chat_id: str, sender_key: str) -> str | None:
        row = session.get(MemberName, (chat_id, sender_key))
        return row.name if row and row.name else None

    def find(
        self, session: Session, chat_id: str, provider_message_id: str | None
    ) -> Remembered | None:
        if not provider_message_id:
            return None
        row = session.scalar(
            select(ChatMessage).where(
                ChatMessage.chat_id == chat_id,
                ChatMessage.provider_message_id == provider_message_id,
            )
        )
        return _to_remembered(row) if row else None

    def recent(
        self,
        session: Session,
        chat_id: str,
        limit: int,
        max_chars: int,
        before_id: int | None = None,
    ) -> list[Remembered]:
        """The newest messages of THIS chat that fit the limits, oldest first."""
        query = select(ChatMessage).where(ChatMessage.chat_id == chat_id)
        if before_id is not None:
            query = query.where(ChatMessage.id < before_id)
        rows = session.scalars(
            query.order_by(ChatMessage.timestamp.desc(), ChatMessage.id.desc()).limit(
                limit
            )
        ).all()
        kept, used = [], 0
        for row in rows:  # newest first: stop when the character budget is used up
            used += len(row.text) + 40
            if used > max_chars and kept:
                break
            kept.append(_to_remembered(row))
        return list(reversed(kept))

    def latest_media(
        self, session: Session, chat_id: str, kinds: set[str], within_seconds: int
    ) -> Remembered | None:
        """The most recent image/sticker/audio message of this chat, if it is recent."""
        row = session.scalar(
            select(ChatMessage)
            .where(
                ChatMessage.chat_id == chat_id,
                ChatMessage.message_type.in_(kinds),
                ChatMessage.timestamp >= int(time.time()) - within_seconds,
            )
            .order_by(ChatMessage.timestamp.desc(), ChatMessage.id.desc())
            .limit(1)
        )
        return _to_remembered(row) if row else None

    # -- housekeeping --------------------------------------------------------------
    def purge(self, session: Session) -> tuple[int, int]:
        """Delete messages older than the retention time, and keep only the newest
        `max_per_chat` of every chat. Also forgets names not seen for 90 days."""
        cutoff = datetime.now(UTC) - timedelta(days=self._retention_days)
        old = session.execute(
            delete(ChatMessage).where(ChatMessage.created_at < cutoff)
        ).rowcount
        extra = 0
        chats = (
            session.execute(
                select(ChatMessage.chat_id)
                .group_by(ChatMessage.chat_id)
                .having(func.count() > self._max_per_chat)
            )
            .scalars()
            .all()
        )
        for chat_id in chats:
            keep = session.scalars(
                select(ChatMessage.id)
                .where(ChatMessage.chat_id == chat_id)
                .order_by(ChatMessage.timestamp.desc(), ChatMessage.id.desc())
                .limit(self._max_per_chat)
            ).all()
            extra += session.execute(
                delete(ChatMessage).where(
                    ChatMessage.chat_id == chat_id, ChatMessage.id.not_in(keep)
                )
            ).rowcount
        session.execute(
            delete(MemberName).where(
                MemberName.updated_at
                < datetime.now(UTC) - timedelta(days=NAME_RETENTION_DAYS)
            )
        )
        return old, extra