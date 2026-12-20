"""Starts the background scheduler that runs the daily group timer."""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from backend.config import settings
from backend.database import SessionLocal, session_scope
from backend.services.conversation_memory import ConversationMemory
from backend.services.group_timer import GroupTimerService, get_timezone
from backend.services.reminder_service import ReminderService
from backend.whatsapp.baileys_adapter import BaileysAdapter

logger = logging.getLogger(__name__)


def build_group_timer_service() -> GroupTimerService:
    adapter = BaileysAdapter(
        base_url=f"http://127.0.0.1:{settings.adapter_port}",
        secret=settings.adapter_shared_secret.get_secret_value(),
    )
    return GroupTimerService(adapter, SessionLocal)


def build_reminder_service() -> ReminderService:
    adapter = BaileysAdapter(
        base_url=f"http://127.0.0.1:{settings.adapter_port}",
        secret=settings.adapter_shared_secret.get_secret_value(),
    )
    return ReminderService(adapter, SessionLocal)


def purge_old_messages() -> None:
    """Forget remembered chat messages older than CHAT_RETENTION_DAYS (and keep each
    chat to its newest CHAT_MAX_STORED_PER_CHAT)."""
    memory = ConversationMemory(
        settings.chat_max_stored_per_chat, settings.chat_retention_days
    )
    with session_scope(SessionLocal) as session:
        old, extra = memory.purge(session)
    if old or extra:
        logger.info("memory: forgot %s old and %s surplus messages", old, extra)


def start_scheduler(
    service: GroupTimerService, reminders: ReminderService | None = None
) -> BackgroundScheduler:
    """Run service.tick() at the 5th second of every minute (Asia/Karachi).
    max_instances=1 and coalesce: a slow tick is never run twice at once, and ticks
    missed while AK was busy are merged into one."""
    scheduler = BackgroundScheduler(timezone=get_timezone())
    scheduler.add_job(
        service.tick,
        CronTrigger(second=5, timezone=get_timezone()),
        id="group_timer",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,
        replace_existing=True,
    )
    if reminders is not None:  # daily Ayat / Dua at 07:00 and 23:00
        scheduler.add_job(
            reminders.tick,
            CronTrigger(second=20, timezone=get_timezone()),
            id="daily_reminder",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=30,
            replace_existing=True,
        )
    scheduler.add_job(
        purge_old_messages,
        CronTrigger(hour=4, minute=15, timezone=get_timezone()),
        id="memory_purge",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
        replace_existing=True,
    )
    scheduler.start()
    logger.info("scheduler started: group timer and daily reminders (Asia/Karachi)")
    return scheduler