"""Daily Ayat / Dua reminders: one at 07:00 (morning) and one at 23:00 (night).

How it works (same idea as the group timer, so it is just as reliable):
* Every minute the scheduler calls tick(). For each group that has AK ON and
  !dailyreminder ON, it asks: "is a reminder slot open right now, and has today's
  reminder for that slot not been sent yet?" The date of the last send is stored in the
  database, so a restart can never send a reminder twice, and a missed minute is caught
  in the next one.
* A slot is open for GRACE_MINUTES after its time. If AK was down longer than that, the
  reminder is skipped for that day: a "morning" reminder at 15:00 would be wrong.
* Switching the reminder ON never sends anything at once: slots that have already
  passed today are marked as done (see skip_passed_slots).
* The reminder comes from a shuffled deck per group and per kind. Every reminder is used
  once before any is repeated, then the deck is shuffled again (and the first card of the
  new deck is never the one that was just sent).
* A failed send is not recorded, so it is retried every minute until the slot closes.
"""

import json
import logging
import random
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.agent import replies
from backend.database import session_scope
from backend.models.group import GroupSetting
from backend.services import group_service
from backend.services.group_timer import local_now
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter

logger = logging.getLogger(__name__)

NIGHT_TIME = "23:00"
MORNING_TIME = "07:00"
GRACE_MINUTES = 30
SLOTS = {"night": NIGHT_TIME, "morning": MORNING_TIME}


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _today(now: datetime) -> str:
    return now.date().isoformat()


def slot_is_due(kind: str, now: datetime, last_sent: str | None) -> bool:
    """True if this kind's slot is open now and today's reminder has not gone out."""
    if last_sent == _today(now):
        return False
    start = _minutes(SLOTS[kind])
    moment = now.hour * 60 + now.minute
    return start <= moment < start + GRACE_MINUTES


def skip_passed_slots(setting: GroupSetting, now: datetime) -> None:
    """Called when the reminder is switched ON: a slot that has already started today
    counts as done, so AK never sends a reminder by surprise; it starts at the next one."""
    moment = now.hour * 60 + now.minute
    if moment >= _minutes(NIGHT_TIME):
        setting.reminder_night_sent = _today(now)
    if moment >= _minutes(MORNING_TIME):
        setting.reminder_morning_sent = _today(now)


# ---- the shuffled deck -------------------------------------------------------------------
def _load_deck(raw: str | None, size: int) -> list[int]:
    """The saved deck, or [] if it is empty, damaged or does not fit the list any more
    (for example after reminders were added), which simply starts a fresh shuffle."""
    try:
        deck = json.loads(raw or "[]")
    except ValueError:
        return []
    ok = (
        isinstance(deck, list)
        and all(isinstance(i, int) and not isinstance(i, bool) for i in deck)
        and all(0 <= i < size for i in deck)
        and len(set(deck)) == len(deck)
    )
    return deck if ok else []


def _shuffled(size: int, not_first: int | None, rng: random.Random) -> list[int]:
    order = list(range(size))
    rng.shuffle(order)
    if not_first is not None and size > 1 and order[0] == not_first:
        order.append(order.pop(0))
    return order


def draw(
    raw_deck: str | None, size: int, rng: random.Random | None = None
) -> tuple[int, str]:
    """Take the next reminder: returns (its index, the deck to save for next time).
    The saved deck is never empty: when the last card is drawn, a new shuffled deck is
    made at once whose first card differs from the one just drawn."""
    rng = rng or random.Random()
    deck = _load_deck(raw_deck, size) or _shuffled(size, None, rng)
    index = deck.pop(0)
    if not deck:
        deck = _shuffled(size, index, rng)
    return index, json.dumps(deck)


class ReminderService:
    def __init__(
        self,
        adapter: WhatsAppAdapter,
        session_factory: sessionmaker,
        clock: Callable[[], datetime] = local_now,
        rng: random.Random | None = None,
    ):
        self._adapter = adapter
        self._sessions = session_factory
        self._clock = clock
        self._rng = rng or random.Random()

    def tick(self) -> None:
        """Run once a minute: send every reminder that is due."""
        now = self._clock()
        due: list[tuple[str, str]] = []
        with session_scope(self._sessions) as session:
            rows = session.scalars(
                select(GroupSetting).where(
                    GroupSetting.reminder_enabled.is_(True),
                    GroupSetting.bot_enabled.is_(True),
                )
            ).all()
            for row in rows:
                for kind in SLOTS:
                    if slot_is_due(kind, now, getattr(row, f"reminder_{kind}_sent")):
                        due.append((row.group_id, kind))
        for group_id, kind in due:  # slow WhatsApp calls run after the database is free
            try:
                self._send(group_id, kind, now)
            except Exception:  # one group's problem must never stop the others
                logger.exception("daily reminder: unexpected error")

    def _send(self, group_id: str, kind: str, now: datetime) -> None:
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, group_id)
            raw = getattr(setting, f"reminder_{kind}_deck")
        index, new_deck = draw(raw, len(replies.REMINDERS[kind]), self._rng)
        try:
            self._adapter.send_text(group_id, replies.daily_reminder(kind, index))
        except AdapterError as err:  # not recorded: the next minute tries again
            logger.warning("daily reminder: could not send the %s reminder: %s", kind, err)
            return
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, group_id)
            setattr(setting, f"reminder_{kind}_deck", new_deck)
            setattr(setting, f"reminder_{kind}_sent", _today(now))
            group_service.log_audit(
                session, group_id, "AK-reminder", f"reminder_{kind}", str(index)
            )