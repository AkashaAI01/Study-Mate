"""The daily group timer: close the group at night, open it in the morning.

How it works (and why it is reliable):
* Every minute the scheduler asks "should this group be CLOSED or OPEN right now?"
  and compares the answer with the state AK last applied (stored in the database).
  Only when the answer CHANGES does AK close or open the group. So a restart, or a
  missed minute, can never skip a close or an open, and AK does not repeat itself.
* A manual !open inside the closed window is respected until the next scheduled change.
* Times are 24-hour HH:MM in Asia/Karachi.
"""

import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.agent import replies
from backend.core.permissions import AdminChecker
from backend.database import session_scope
from backend.models.group import GroupSetting
from backend.services import group_service
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter

logger = logging.getLogger(__name__)

TIMEZONE_NAME = "Asia/Karachi"
DEFAULT_CLOSE = "23:00"
DEFAULT_OPEN = "07:00"
MAX_ATTEMPTS = 3  # tries before the admins are told that closing/opening failed
ACTOR = "AK-timer"

_TIME = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def get_timezone():
    """Asia/Karachi. Windows has no time-zone database of its own: the `tzdata` package
    provides it. Pakistan has no daylight saving (always UTC+5), so if even that is
    missing, a fixed UTC+5 gives the same answer."""
    try:
        return ZoneInfo(TIMEZONE_NAME)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5), "PKT")


def local_now() -> datetime:
    return datetime.now(get_timezone())


def parse_time(text: str | None) -> str | None:
    """'7:00' or '07:00' -> '07:00'. Anything that is not a 24-hour HH:MM -> None."""
    match = _TIME.fullmatch((text or "").strip())
    return f"{int(match.group(1)):02d}:{match.group(2)}" if match else None


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def current_phase(close: str, open_: str, now: datetime) -> str:
    """'closed' if the group should be closed at this moment, otherwise 'open'.
    Works for overnight windows (23:00 to 07:00) and same-day windows (01:00 to 06:00)."""
    close_at, open_at, moment = _minutes(close), _minutes(open_), now.hour * 60 + now.minute
    if close_at == open_at:
        return "open"  # not a valid timer; never close
    if close_at < open_at:
        return "closed" if close_at <= moment < open_at else "open"
    return "closed" if moment >= close_at or moment < open_at else "open"


class GroupTimerService:
    def __init__(
        self,
        adapter: WhatsAppAdapter,
        session_factory: sessionmaker,
        clock: Callable[[], datetime] = local_now,
        max_attempts: int = MAX_ATTEMPTS,
    ):
        self._adapter = adapter
        self._sessions = session_factory
        self._clock = clock
        self._max_attempts = max_attempts
        self._admins = AdminChecker(adapter)

    def tick(self) -> None:
        """Run once a minute: bring every timed group to the state it should be in."""
        now = self._clock()
        due: list[tuple[str, str]] = []
        with session_scope(self._sessions) as session:
            rows = session.scalars(
                select(GroupSetting).where(
                    GroupSetting.timer_enabled.is_(True),
                    GroupSetting.bot_enabled.is_(True),
                )
            ).all()
            for row in rows:
                phase = current_phase(
                    row.timer_close or DEFAULT_CLOSE, row.timer_open or DEFAULT_OPEN, now
                )
                if phase != (row.timer_phase or ""):
                    due.append((row.group_id, phase))
        for group_id, phase in due:  # slow WhatsApp calls happen after the database is free
            try:
                self._apply(group_id, phase)
            except Exception:  # one group's problem must never stop the others
                logger.exception("group timer: unexpected error")

    def _apply(self, group_id: str, phase: str) -> None:
        closing = phase == "closed"
        try:
            self._adapter.set_group_closed(group_id, closing)
        except AdapterError as err:
            logger.warning("group timer: could not %s the group: %s", phase, err)
            self._failed(group_id, phase)
            return
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, group_id)
            setting.timer_phase = phase
            setting.timer_failures = 0
            group_service.log_audit(
                session, group_id, ACTOR, "timer_close" if closing else "timer_open"
            )
        self._send(
            group_id, replies.timer_closed_notice() if closing else replies.timer_opened_notice()
        )

    def _failed(self, group_id: str, phase: str) -> None:
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, group_id)
            setting.timer_failures = (setting.timer_failures or 0) + 1
            attempts = setting.timer_failures
            giving_up = attempts >= self._max_attempts
            if giving_up:  # stop retrying until the next scheduled change
                setting.timer_phase = phase
                setting.timer_failures = 0
                group_service.log_audit(
                    session,
                    group_id,
                    ACTOR,
                    "timer_close" if phase == "closed" else "timer_open",
                    outcome="failed",
                )
        if giving_up:
            self._alert_admins(group_id, closing=phase == "closed")

    def _alert_admins(self, group_id: str, closing: bool) -> None:
        try:
            bots = self._adapter.bot_ids()
        except AdapterError:
            bots = []
        admins = self._admins.admin_ids(group_id, exclude=bots)
        users = [a.split("@")[0] for a in admins]
        self._send(group_id, replies.timer_failed(users, closing), admins)

    def _send(self, group_id: str, text: str, mentions: list[str] | None = None) -> None:
        try:
            self._adapter.send_text(group_id, text, mentions)
        except AdapterError as err:
            logger.warning("group timer: could not send a message: %s", err)