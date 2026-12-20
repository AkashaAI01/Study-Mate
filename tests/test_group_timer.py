"""The daily group timer: time rules, the !grouptimer command, the scheduler job."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.agent import replies
from backend.config import settings as app_settings
from backend.core.scheduler import start_scheduler
from backend.database import session_scope
from backend.models.group import AuditLog, GroupSetting
from backend.services import group_service, group_timer
from backend.services.group_timer import (
    GroupTimerService,
    current_phase,
    get_timezone,
    parse_time,
)
from backend.whatsapp.adapter import AdapterError
from tests.helpers import ADMIN_LID, GROUP, Stack, group_info

GROUP_B = "120363000000000002@g.us"
KARACHI = get_timezone()


def at(hour: int, minute: int = 0, day: int = 6) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=KARACHI)


# ---- time rules ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("23:00", "23:00"),
        ("7:00", "07:00"),
        (" 07:05 ", "07:05"),
        ("00:00", "00:00"),
        ("24:00", None),
        ("23:60", None),
        ("noon", None),
        ("7", None),
        ("7:5", None),
        ("11pm", None),
        ("", None),
        (None, None),
        ("12:00:00", None),
    ],
)
def test_times_must_be_24_hour_hh_mm(text, expected):
    assert parse_time(text) == expected


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ((22, 59), "open"),
        ((23, 0), "closed"),
        ((23, 59), "closed"),
        ((0, 0), "closed"),
        ((3, 30), "closed"),
        ((6, 59), "closed"),
        ((7, 0), "open"),
        ((12, 0), "open"),
    ],
)
def test_an_overnight_window_closes_at_night_and_opens_in_the_morning(moment, expected):
    assert current_phase("23:00", "07:00", at(*moment)) == expected


def test_a_same_day_window_and_an_invalid_window():
    assert current_phase("01:00", "06:00", at(0, 59)) == "open"
    assert current_phase("01:00", "06:00", at(1, 0)) == "closed"
    assert current_phase("01:00", "06:00", at(6, 0)) == "open"
    assert current_phase("08:00", "08:00", at(8, 0)) == "open"  # never closes


def test_karachi_time_is_used_not_the_servers_time():
    assert at(12).utcoffset() == timedelta(hours=5)
    utc_evening = datetime(2026, 12, 6, 18, 30, tzinfo=timezone.utc)  # 23:30 in Karachi
    assert current_phase("23:00", "07:00", utc_evening.astimezone(KARACHI)) == "closed"
    assert (
        current_phase("23:00", "07:00", utc_evening) == "open"
    )  # raw UTC would be wrong


def test_a_missing_timezone_database_falls_back_to_utc_plus_5(monkeypatch):
    def missing(_name):
        raise group_timer.ZoneInfoNotFoundError("no tzdata")

    monkeypatch.setattr(group_timer, "ZoneInfo", missing)
    zone = group_timer.get_timezone()
    assert datetime(2026, 12, 6, 12, tzinfo=zone).utcoffset() == timedelta(hours=5)


# ---- the !grouptimer command ------------------------------------------------------------
def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    stack.router._groups._now = lambda: at(14, 5)  # a fixed clock: 14:05 in Karachi
    return stack


def setting_of(stack: Stack, group: str = GROUP) -> dict:
    with session_scope(stack.sessions) as session:
        row = session.get(GroupSetting, group)
        return {
            "enabled": row.timer_enabled,
            "close": row.timer_close,
            "open": row.timer_open,
            "phase": row.timer_phase,
        }


def test_only_the_owner_and_group_admins_may_use_it():
    stack = ready()
    stack.send("!grouptimer on")
    stack.send("!grouptimer close 22:00")
    assert stack.replies == [replies.ONLY_ADMINS] * 2
    assert setting_of(stack)["enabled"] is False
    stack.as_admin("!grouptimer on")
    assert setting_of(stack)["enabled"] is True
    stack.as_owner(
        "!grouptimer off"
    )  # the owner is not a WhatsApp admin in the test group
    assert setting_of(stack)["enabled"] is False


def test_on_and_off_are_saved_with_defaults_of_23_00_and_07_00():
    stack = ready()
    assert (
        setting_of(stack)["close"] == "23:00" and setting_of(stack)["open"] == "07:00"
    )
    stack.as_admin("!grouptimer on")
    assert "Group timer is ON" in stack.replies[-1] and "23:00" in stack.replies[-1]
    assert setting_of(stack)["enabled"] is True
    stack.as_admin("!grouptimer off")
    assert replies.timer_off() == stack.replies[-1]
    assert setting_of(stack) == {
        "enabled": False,
        "close": "23:00",
        "open": "07:00",
        "phase": "",
    }


def test_closing_and_opening_times_are_validated_normalised_and_saved():
    stack = ready()
    stack.as_admin("!grouptimer close 22:30")
    stack.as_admin("!grouptimer open 6:15")
    assert (
        setting_of(stack)["close"] == "22:30" and setting_of(stack)["open"] == "06:15"
    )
    assert "22:30" in stack.replies[-2] and "The timer is OFF" in stack.replies[-2]
    for bad in (
        "!grouptimer close 25:00",
        "!grouptimer open noon",
        "!grouptimer close",
        "!grouptimer open 7pm",
        "!grouptimer close 1 2",
        "!grouptimer",
        "!grouptimer later",
    ):
        before = len(stack.replies)
        stack.as_admin(bad)
        assert stack.replies[before:] == [replies.timer_usage()], bad
    assert setting_of(stack)["close"] == "22:30"  # bad input changed nothing


def test_the_two_times_must_differ():
    stack = ready()
    stack.as_admin("!grouptimer close 07:00")  # the opening time
    assert stack.replies[-1] == replies.timer_same_time()
    assert setting_of(stack)["close"] == "23:00"
    stack.as_admin("!grouptimer open 23:00")
    assert stack.replies[-1] == replies.timer_same_time()


def test_status_shows_the_settings_the_time_zone_and_the_admin_state():
    stack = ready()
    stack.as_admin("!grouptimer close 22:00")
    stack.as_admin("!grouptimer status")
    text = stack.replies[-1]
    assert "OFF" in text and "22:00" in text and "07:00" in text
    assert "Asia/Karachi" in text and "14:05" in text and "group admin: yes" in text
    stack.adapter.groups[GROUP]["bot_is_admin"] = False
    stack.router._groups._admins._cache.clear()
    stack.as_admin("!grouptimer status")
    assert "group admin: no" in stack.replies[-1]


def test_every_group_keeps_its_own_timer():
    stack = ready()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.as_admin("!grouptimer close 21:00")
    stack.as_admin("!grouptimer on")
    stack.as_admin("!grouptimer open 05:00", chat_id=GROUP_B)
    assert setting_of(stack) == {
        "enabled": True,
        "close": "21:00",
        "open": "07:00",
        "phase": "open",
    }
    assert setting_of(stack, GROUP_B) == {
        "enabled": False,
        "close": "23:00",
        "open": "05:00",
        "phase": "",
    }


def test_switching_the_timer_on_never_closes_or_opens_the_group_by_surprise():
    stack = ready()
    stack.router._groups._now = lambda: at(23, 30)  # inside the closed window
    stack.as_admin("!grouptimer on")
    assert stack.adapter.closed_calls == []
    assert setting_of(stack)["phase"] == "closed"  # it just remembers; acts at 07:00
    stack.as_admin("!grouptimer close 23:45")  # changing a time does not act either
    assert stack.adapter.closed_calls == [] and setting_of(stack)["phase"] == "open"


def test_the_timer_command_is_silent_when_ak_is_off_and_close_open_still_work():
    quiet = Stack()
    quiet.as_admin("!grouptimer on")
    assert quiet.replies == []
    stack = ready()
    stack.as_admin("!close")
    stack.as_admin("!open")
    assert stack.adapter.closed_calls == [(GROUP, True), (GROUP, False)]


def test_help_lists_the_timer_and_the_announcement_commands():
    text = replies.help_text("AK")
    assert "!grouptimer" in text and "!tagall" in text


# ---- the timer service (what the scheduler runs every minute) ------------------------------
def timed(
    stack: Stack,
    group: str = GROUP,
    close="23:00",
    open_="07:00",
    phase="open",
    enabled=True,
    bot_on=True,
) -> None:
    with session_scope(stack.sessions) as session:
        row = group_service.get_setting(session, group)
        row.bot_enabled, row.timer_enabled = bot_on, enabled
        row.timer_close, row.timer_open, row.timer_phase = close, open_, phase


def service(stack: Stack, now: list) -> GroupTimerService:
    return GroupTimerService(stack.adapter, stack.sessions, clock=lambda: now[0])


def test_the_group_closes_at_the_closing_time_and_only_once():
    stack, now = Stack(), [at(22, 59)]
    timed(stack)
    timer = service(stack, now)
    timer.tick()
    assert stack.adapter.closed_calls == []
    now[0] = at(23, 0)
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]
    assert stack.replies[-1] == replies.timer_closed_notice()
    for minute in (1, 2, 30):
        now[0] = at(23, minute)
        timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]  # not repeated every minute
    with session_scope(stack.sessions) as session:
        actions = [a.action for a in session.scalars(select(AuditLog))]
    assert "timer_close" in actions


def test_the_group_opens_at_the_opening_time():
    stack, now = Stack(), [at(6, 59)]
    timed(stack, phase="closed")
    timer = service(stack, now)
    timer.tick()
    assert stack.adapter.closed_calls == []
    now[0] = at(7, 0)
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, False)]
    assert stack.replies[-1] == replies.timer_opened_notice()


def test_a_restart_or_missed_minutes_do_not_skip_a_close():
    stack = Stack()
    timed(stack, phase="open")  # AK was off at 23:00 and starts again at 03:20
    service(stack, [at(3, 20)]).tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]
    # and a brand-new service object (a restart) remembers it from the database
    service(stack, [at(3, 21)]).tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]


def test_a_manual_open_inside_the_closed_window_is_respected_until_the_next_change():
    stack, now = Stack(), [at(23, 0)]
    timed(stack)
    timer = service(stack, now)
    timer.tick()  # closed by the timer
    now[0] = at(
        3, 0
    )  # an admin opened it by hand during the night: the timer stays quiet
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]
    now[0] = at(7, 0)
    timer.tick()
    assert stack.adapter.closed_calls[-1] == (GROUP, False)


def test_a_group_with_the_timer_off_or_with_ak_off_is_left_alone():
    stack = Stack()
    timed(stack, enabled=False)
    timed(stack, GROUP_B, bot_on=False)
    service(stack, [at(23, 30)]).tick()
    assert stack.adapter.closed_calls == []


def test_each_group_follows_its_own_times():
    stack, now = Stack(), [at(21, 0)]
    timed(stack, close="21:00", open_="05:00")
    timed(stack, GROUP_B, close="23:00", open_="07:00")
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    timer = service(stack, now)
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]
    now[0] = at(23, 0)
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True), (GROUP_B, True)]


def test_a_failed_close_is_retried_and_then_the_admins_are_told_once():
    stack, now = Stack(), [at(23, 0)]
    timed(stack)
    calls = []

    def refused(chat_id, closed):
        calls.append(closed)
        raise AdapterError("not an admin")

    stack.adapter.set_group_closed = refused
    timer = service(stack, now)
    timer.tick()
    timer.tick()
    assert len(calls) == 2 and stack.replies == []  # still trying quietly
    timer.tick()
    assert len(calls) == 3
    assert "could not close the group automatically" in stack.replies[-1]
    assert ADMIN_LID in stack.adapter.sent_mentions[-1]
    for minute in range(1, 6):  # it stops trying until the next scheduled change
        now[0] = at(23, minute)
        timer.tick()
    assert len(calls) == 3 and len(stack.replies) == 1
    with session_scope(stack.sessions) as session:
        failed = [
            a.outcome
            for a in session.scalars(select(AuditLog))
            if a.action == "timer_close"
        ]
    assert failed == ["failed"]


def test_a_close_that_works_on_the_second_try_resets_the_failure_count():
    stack, now = Stack(), [at(23, 0)]
    timed(stack)
    real, tries = stack.adapter.set_group_closed, []

    def flaky(chat_id, closed):
        tries.append(1)
        if len(tries) == 1:
            raise AdapterError("temporary")
        real(chat_id, closed)

    stack.adapter.set_group_closed = flaky
    timer = service(stack, now)
    timer.tick()
    timer.tick()
    assert stack.adapter.closed_calls == [(GROUP, True)]
    assert stack.replies == [replies.timer_closed_notice()]
    with session_scope(stack.sessions) as session:
        assert session.get(GroupSetting, GROUP).timer_failures == 0


def test_one_failing_group_does_not_stop_the_others():
    stack, now = Stack(), [at(23, 0)]
    timed(stack)
    timed(stack, GROUP_B)
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    real = stack.adapter.set_group_closed

    def first_fails(chat_id, closed):
        if chat_id == GROUP:
            raise RuntimeError("something unexpected")
        real(chat_id, closed)

    stack.adapter.set_group_closed = first_fails
    service(stack, now).tick()
    assert stack.adapter.closed_calls == [(GROUP_B, True)]


# ---- the scheduler and app start-up --------------------------------------------------------
def test_the_scheduler_job_runs_every_minute_in_karachi_time_without_overlap():
    timer = service(Stack(), [at(12)])
    scheduler = start_scheduler(timer)
    try:
        job = scheduler.get_job("group_timer")
        assert job.max_instances == 1 and job.coalesce is True
        assert str(job.trigger.timezone) == "Asia/Karachi"
        before = at(22, 59, day=6).replace(second=30)
        assert job.trigger.get_next_fire_time(None, before) == at(23, 0).replace(
            second=5
        )
    finally:
        scheduler.shutdown(wait=False)


def start_app(monkeypatch, enabled: bool, boom: bool = False) -> dict:
    import backend.main as main

    seen = {"started": 0, "stopped": 0}

    class Dummy:
        def shutdown(self, wait=False):
            seen["stopped"] += 1

    def fake_start(service, reminders=None):
        seen["started"] += 1
        if boom:
            raise RuntimeError("cannot start")
        return Dummy()

    monkeypatch.setattr(main, "init_db", lambda: None)  # never touch the real database
    monkeypatch.setattr(main, "build_group_timer_service", lambda: object())
    monkeypatch.setattr(main, "build_reminder_service", lambda: object())
    monkeypatch.setattr(main, "start_scheduler", fake_start)
    monkeypatch.setattr(app_settings, "scheduler_enabled", enabled)
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
    return seen


def test_the_app_starts_and_stops_the_scheduler(monkeypatch):
    assert start_app(monkeypatch, True) == {"started": 1, "stopped": 1}


def test_the_scheduler_can_be_switched_off(monkeypatch):
    assert start_app(monkeypatch, False) == {"started": 0, "stopped": 0}


def test_the_app_still_starts_if_the_scheduler_cannot(monkeypatch):
    assert start_app(monkeypatch, True, boom=True) == {"started": 1, "stopped": 0}