"""Starts the background scheduler that runs the daily group timer."""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from backend.config import settings
from backend.database import SessionLocal
from backend.services.group_timer import GroupTimerService, get_timezone
from backend.whatsapp.baileys_adapter import BaileysAdapter

logger = logging.getLogger(__name__)


def build_group_timer_service() -> GroupTimerService:
    adapter = BaileysAdapter(
        base_url=f"http://127.0.0.1:{settings.adapter_port}",
        secret=settings.adapter_shared_secret.get_secret_value(),
    )
    return GroupTimerService(adapter, SessionLocal)


def start_scheduler(service: GroupTimerService) -> BackgroundScheduler:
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
    scheduler.start()
    logger.info("group timer scheduler started (Asia/Karachi)")
    return scheduler