"""Daily Ayat / Dua reminders: the !dailyreminder command, the shuffled deck, the 07:00
and 23:00 slots, and the scheduler job."""

import json
import random
from datetime import datetime

import pytest
from sqlalchemy import select

from backend.agent import replies
from backend.core.scheduler import start_scheduler
from backend.database import session_scope
from backend.models.group import AuditLog, GroupSetting
from backend.services import group_service, reminder_service
from backend.services.group_timer import get_timezone
from backend.services.reminder_service import ReminderService, draw, slot_is_due
from backend.whatsapp.adapter import AdapterError
from tests.helpers import GROUP, Stack, group_info

GROUP_B = "120363000000000002@g.us"
KARACHI = get_timezone()


def at(hour: int, minute: int = 0, day: int = 6) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=KARACHI)


def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    stack.router._groups._now = lambda: at(14, 5)
    return stack


def row_of(stack: Stack, group: str = GROUP) -> dict:
    with session_scope(stack.sessions) as session:
        row = session.get(GroupSetting, group)
        return {
            "enabled": row.reminder_enabled,
            "night": row.reminder_night_sent,
            "morning": row.reminder_morning_sent,
        }


def enable(stack: Stack, group: str = GROUP, bot_on: bool = True) -> None:
    with session_scope(stack.sessions) as session:
        row = group_service.get_setting(session, group)
        row.bot_enabled, row.reminder_enabled = bot_on, True


def service(stack: Stack, now: list, seed: int = 1) -> ReminderService:
    return ReminderService(
        stack.adapter, stack.sessions, clock=lambda: now[0], rng=random.Random(seed)
    )


# ---- the reminder lists ------------------------------------------------------------------
def test_there_are_twenty_night_and_twenty_morning_reminders():
    assert len(replies.NIGHT_REMINDERS) == 20 and len(replies.MORNING_REMINDERS) == 20
    for items in replies.REMINDERS.values():
        assert all(isinstance(i, str) and "Reference:" in i for i in items)


@pytest.mark.parametrize("kind", ["night", "morning"])
def test_every_reminder_builds_a_signed_message(kind):
    for index in range(20):
        text = replies.daily_reminder(kind, index)
        assert replies.REMINDERS[kind][index] in text
        assert text.endswith(replies.SIGNATURE)


def test_the_closing_and_opening_notices_no_longer_carry_a_reminder():
    for text in (replies.timer_closed_notice(), replies.timer_opened_notice()):
        assert "Reference:" not in text


# ---- the shuffled deck -------------------------------------------------------------------
def test_every_reminder_is_used_once_before_any_is_repeated():
    rng, deck, seen = random.Random(7), "", []
    for _ in range(20):
        index, deck = draw(deck, 20, rng)
        seen.append(index)
    assert sorted(seen) == list(range(20))
    assert seen != list(range(20))  # it really is shuffled


def test_the_first_card_of_a_new_deck_is_never_the_one_just_sent():
    for seed in range(300):
        rng, deck, last = random.Random(seed), "", None
        for _ in range(45):
            index, deck = draw(deck, 20, rng)
            assert index != last
            last = index


@pytest.mark.parametrize("bad", ["", "nonsense", "{}", "[1, 1]", "[99]", "[-1]", "[true]", '["a"]'])
def test_a_damaged_or_outdated_deck_just_starts_a_new_shuffle(bad):
    index, deck = draw(bad, 20, random.Random(3))
    assert 0 <= index < 20
    assert sorted(json.loads(deck)) != [] and index not in json.loads(deck)


# ---- the two time slots ------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kind", "moment", "expected"),
    [
        ("morning", (6, 59), False),
        ("morning", (7, 0), True),
        ("morning", (7, 29), True),
        ("morning", (7, 30), False),
        ("night", (22, 59), False),
        ("night", (23, 0), True),
        ("night", (23, 29), True),
        ("night", (23, 30), False),
    ],
)
def test_a_slot_is_open_for_thirty_minutes_from_its_time(kind, moment, expected):
    assert slot_is_due(kind, at(*moment), "") is expected


def test_a_slot_that_was_already_sent_today_is_not_due_again():
    assert slot_is_due("morning", at(7, 5), "2026-12-06") is False
    assert slot_is_due("morning", at(7, 5), "2026-12-05") is True


# ---- the command -------------------------------------------------------------------------
def test_only_the_owner_and_group_admins_may_use_it():
    stack = ready()
    stack.send("!dailyreminder on")
    assert stack.replies == [replies.ONLY_ADMINS]
    assert row_of(stack)["enabled"] is False
    stack.as_admin("!dailyreminder on")
    assert row_of(stack)["enabled"] is True
    stack.as_owner("!dailyreminder off")
    assert row_of(stack)["enabled"] is False


def test_on_off_and_status_answer_with_the_schedule():
    stack = ready()
    stack.as_admin("!dailyreminder on")
    assert stack.replies[-1] == replies.reminder_on("23:00", "07:00")
    stack.as_admin("!dailyreminder on")
    assert stack.replies[-1] == replies.reminder_already(True)
    stack.as_admin("!dailyreminder status")
    text = stack.replies[-1]
    assert "ON" in text and "07:00" in text and "23:00" in text and "14:05" in text
    stack.as_admin("!dailyreminder off")
    assert stack.replies[-1] == replies.reminder_off()
    stack.as_admin("!dailyreminder off")
    assert stack.replies[-1] == replies.reminder_already(False)


@pytest.mark.parametrize(
    "text", ["!dailyreminder", "!dailyreminder maybe", "!dailyreminder on now"]
)
def test_a_wrong_command_gets_the_usage_hint_and_changes_nothing(text):
    stack = ready()
    stack.as_admin(text)
    assert stack.replies == [replies.reminder_usage()]
    assert row_of(stack)["enabled"] is False


def test_compact_and_start_stop_forms_work():
    stack = ready()
    stack.as_admin("!dailyreminderon")
    assert row_of(stack)["enabled"] is True
    stack.as_admin("!dailyreminder stop")
    assert row_of(stack)["enabled"] is False
    stack.as_admin("!dailyreminder start")
    assert row_of(stack)["enabled"] is True


def test_it_is_silent_when_ak_is_off_in_the_group():
    quiet = Stack()
    quiet.as_admin("!dailyreminder on")
    assert quiet.replies == []


def test_every_group_keeps_its_own_switch_and_the_help_lists_the_command():
    stack = ready()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.as_admin("!dailyreminder on")
    assert row_of(stack)["enabled"] is True and row_of(stack, GROUP_B)["enabled"] is False
    assert "!dailyreminder" in replies.help_text("AK")


def test_switching_on_never_sends_a_reminder_by_surprise():
    stack = ready()
    stack.router._groups._now = lambda: at(23, 10)  # inside tonight's slot
    stack.as_admin("!dailyreminder on")
    assert row_of(stack)["night"] == "2026-12-06" and row_of(stack)["morning"] == "2026-12-06"
    service(stack, [at(23, 11)]).tick()
    assert [t for t in stack.replies if "REMINDER" in t and "ON" not in t] == []
    # but tomorrow morning it does arrive
    service(stack, [at(7, 0, day=7)]).tick()
    assert "MORNING REMINDER" in stack.replies[-1]


def test_switching_on_before_a_slot_keeps_that_slot_for_today():
    stack = ready()
    stack.as_admin("!dailyreminder on")  # 14:05
    assert row_of(stack) == {"enabled": True, "night": "", "morning": "2026-12-06"}


# ---- the service (what the scheduler runs every minute) ------------------------------------
def test_the_night_reminder_arrives_at_23_00_and_only_once():
    stack, now = Stack(), [at(22, 59)]
    enable(stack)
    reminder = service(stack, now)
    reminder.tick()
    assert stack.replies == []
    for minute in (0, 1, 2, 15):
        now[0] = at(23, minute)
        reminder.tick()
    assert len(stack.replies) == 1
    assert "NIGHT REMINDER" in stack.replies[0]
    assert any(r in stack.replies[0] for r in replies.NIGHT_REMINDERS)
    with session_scope(stack.sessions) as session:
        assert "reminder_night" in [a.action for a in session.scalars(select(AuditLog))]


def test_the_morning_reminder_arrives_at_07_00_from_the_morning_list():
    stack, now = Stack(), [at(6, 59)]
    enable(stack)
    reminder = service(stack, now)
    reminder.tick()
    now[0] = at(7, 0)
    reminder.tick()
    assert len(stack.replies) == 1 and "MORNING REMINDER" in stack.replies[0]
    assert any(r in stack.replies[0] for r in replies.MORNING_REMINDERS)


def test_a_restart_does_not_send_the_same_reminder_twice():
    stack = Stack()
    enable(stack)
    service(stack, [at(23, 0)]).tick()
    service(stack, [at(23, 1)]).tick()  # a brand-new service object remembers it
    assert len(stack.replies) == 1


def test_a_reminder_is_skipped_if_ak_was_down_past_the_slot():
    stack = Stack()
    enable(stack)
    service(stack, [at(15, 0)]).tick()  # AK was down all morning
    assert stack.replies == []


def test_a_new_day_sends_a_new_reminder_and_nothing_repeats_in_a_cycle():
    stack = Stack()
    enable(stack)
    now = [at(7, 0)]
    reminder = service(stack, now)
    for day in range(6, 26):  # 20 mornings
        now[0] = at(7, 0, day=day)
        reminder.tick()
    assert len(stack.replies) == 20
    assert len(set(stack.replies)) == 20  # all different: every Ayat/Dua used once


def test_night_and_morning_decks_are_independent():
    stack = Stack()
    enable(stack)
    now = [at(7, 0)]
    reminder = service(stack, now)
    reminder.tick()
    now[0] = at(23, 0)
    reminder.tick()
    with session_scope(stack.sessions) as session:
        row = session.get(GroupSetting, GROUP)
        assert len(json.loads(row.reminder_morning_deck)) == 19
        assert len(json.loads(row.reminder_night_deck)) == 19


def test_groups_that_are_off_or_where_ak_is_off_are_left_alone():
    stack = Stack()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    with session_scope(stack.sessions) as session:
        group_service.get_setting(session, GROUP).bot_enabled = True  # reminder OFF
    enable(stack, GROUP_B, bot_on=False)  # reminder ON but AK OFF
    service(stack, [at(23, 0)]).tick()
    assert stack.replies == []


def test_each_group_gets_its_own_reminder():
    stack = Stack()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    enable(stack)
    enable(stack, GROUP_B)
    service(stack, [at(23, 0)]).tick()
    assert sorted(chat for chat, _ in stack.adapter.sent) == sorted([GROUP, GROUP_B])


def test_a_failed_send_is_retried_the_next_minute_and_never_blocks_other_groups():
    stack = Stack()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    enable(stack)
    enable(stack, GROUP_B)
    real_send = stack.adapter.send_text

    def flaky(chat_id, text, mentions=None):
        if chat_id == GROUP:
            raise AdapterError("offline")
        return real_send(chat_id, text, mentions)

    stack.adapter.send_text = flaky
    now = [at(23, 0)]
    reminder = service(stack, now)
    reminder.tick()
    assert [chat for chat, _ in stack.adapter.sent] == [GROUP_B]  # B was not blocked
    assert row_of(stack)["night"] == ""  # A's failure was not recorded
    stack.adapter.send_text = real_send
    now[0] = at(23, 1)
    reminder.tick()
    assert [chat for chat, _ in stack.adapter.sent] == [GROUP_B, GROUP]


# ---- the scheduler -------------------------------------------------------------------------
def test_the_scheduler_runs_the_reminder_job_every_minute_in_karachi_time():
    stack = Stack()
    scheduler = start_scheduler(
        reminder_service.ReminderService(stack.adapter, stack.sessions),
        reminder_service.ReminderService(stack.adapter, stack.sessions),
    )
    try:
        job = scheduler.get_job("daily_reminder")
        assert job.max_instances == 1 and job.coalesce is True
        assert str(job.trigger.timezone) == "Asia/Karachi"
        before = at(22, 59).replace(second=30)
        assert job.trigger.get_next_fire_time(None, before) == at(23, 0).replace(second=20)
    finally:
        scheduler.shutdown(wait=False)