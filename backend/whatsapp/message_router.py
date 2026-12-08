import logging

from sqlalchemy.orm import sessionmaker

from backend.agent import replies
from backend.agent.academic_qa import QAService
from backend.agent.chat import ChatService
from backend.config import Settings
from backend.core.logging import mask_id
from backend.core.permissions import AdminChecker, is_owner
from backend.core.rate_limit import SlidingWindowLimiter
from backend.services.drive_knowledge import DriveKnowledge
from backend.services.drive_library import DriveLibrary
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent
from backend.whatsapp.group_handler import GroupHandler, parse_command

logger = logging.getLogger(__name__)

MAX_REPLIES_PER_CHAT_PER_MINUTE = 5
MAX_NOTICES_PER_CHAT_PER_MINUTE = 10


class MessageRouter:
    """Sends each incoming event to the right handler: groups to the
    GroupHandler, personal chats to the (for now owner-only) personal path."""

    def __init__(
        self,
        adapter: WhatsAppAdapter,
        settings: Settings,
        limiter: SlidingWindowLimiter,
        group_handler: GroupHandler,
    ):
        self._adapter = adapter
        self._settings = settings
        self._limiter = limiter
        self._groups = group_handler

    def handle_event(self, event: IncomingEvent) -> None:
        if event.event_type != "message":
            return  # joins, leaves and the like are handled in a later step
        try:
            if event.is_group:
                self._groups.handle(event)
            else:
                self._personal(event)
        except Exception:
            # One bad event must never stop the next ones.
            logger.exception(
                "router: unexpected error for chat=%s", mask_id(event.chat_id)
            )

    def _personal(self, event: IncomingEvent) -> None:
        text = (event.text or "").strip()
        if not text:
            return
        # Deny by default: personal chats are for the owner only until Day 8.
        if not is_owner(
            self._settings.owner_number, [event.sender_id, event.sender_alt_id]
        ):
            return
        name = self._settings.agent_name
        command = parse_command(text, name)
        is_help = command is not None and command.name == "help"
        reply = replies.help_text(name) if is_help else replies.greeting(name)
        reply = replies.with_signature(reply)
        if not self._limiter.allow(event.chat_id):
            return
        try:
            self._adapter.send_text(event.chat_id, reply)
        except AdapterError as err:
            logger.warning("router: could not send the reply: %s", err)


def build_router(
    adapter: WhatsAppAdapter,
    settings: Settings,
    session_factory: sessionmaker,
    qa: QAService,
    chat: ChatService | None = None,
    drive: DriveLibrary | None = None,
    knowledge: DriveKnowledge | None = None,
) -> MessageRouter:
    """Wire the router together. The webhook and the tests both use this."""
    limiter = SlidingWindowLimiter(MAX_REPLIES_PER_CHAT_PER_MINUTE, window_seconds=60)
    notice_limiter = SlidingWindowLimiter(
        MAX_NOTICES_PER_CHAT_PER_MINUTE, window_seconds=60
    )
    admins = AdminChecker(adapter)
    groups = GroupHandler(
        adapter,
        settings,
        limiter,
        notice_limiter,
        session_factory,
        admins,
        qa,
        chat,
        drive=drive,
        knowledge=knowledge,
    )
    return MessageRouter(adapter, settings, limiter, groups)