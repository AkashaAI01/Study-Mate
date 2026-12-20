from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class GroupSetting(Base):
    """Per-group switches. Everything is OFF until a group admin turns it on."""

    __tablename__ = "group_settings"

    group_id: Mapped[str] = mapped_column(String, primary_key=True)
    bot_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    sticker_protection: Mapped[bool] = mapped_column(Boolean, default=False)
    group_status_protection: Mapped[bool] = mapped_column(Boolean, default=False)
    ask_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    chat_enabled: Mapped[bool] = mapped_column(Boolean, default=False)  # AK AI Chat
    # Daily group timer (times are 24-hour HH:MM in Asia/Karachi)
    timer_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    timer_close: Mapped[str] = mapped_column(String, default="23:00")
    timer_open: Mapped[str] = mapped_column(String, default="07:00")
    timer_phase: Mapped[str] = mapped_column(String, default="")  # last applied: closed/open
    timer_failures: Mapped[int] = mapped_column(Integer, default=0)
    # Daily Ayat / Dua reminders (23:00 night, 07:00 morning, Asia/Karachi)
    reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_night_sent: Mapped[str] = mapped_column(String, default="")  # last date sent
    reminder_morning_sent: Mapped[str] = mapped_column(String, default="")
    reminder_night_deck: Mapped[str] = mapped_column(String, default="")  # shuffled, JSON
    reminder_morning_deck: Mapped[str] = mapped_column(String, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class GroupWarning(Base):
    """How many warnings a member has in one group, per kind (for example sticker)."""

    __tablename__ = "group_warnings"

    group_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class AuditLog(Base):
    """A record of every sensitive thing AK did or refused to do."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    group_id: Mapped[str] = mapped_column(String)
    actor: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    target: Mapped[str] = mapped_column(String, default="")
    outcome: Mapped[str] = mapped_column(String, default="ok")