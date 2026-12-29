import logging

from sqlalchemy.orm import sessionmaker

from backend.agent import replies
from backend.agent.academic_qa import QAService
from backend.config import Settings
from backend.core.identity import resolve_private_speaker
from backend.core.logging import mask_id
from backend.core.pending import RecentMessageIds
from backend.core.permissions import AdminChecker
from backend.core.rate_limit import SlidingWindowLimiter
from backend.services.ai_assistant import AIAssistant
from backend.services.drive_knowledge import DriveKnowledge
from backend.services.drive_library import DriveLibrary
from backend.solver.service import SolveService
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent, jid_user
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
        assistant: AIAssistant | None = None,
    ):
        self._adapter = adapter
        self._settings = settings
        self._limiter = limiter
        self._groups = group_handler
        self._assistant = (
            assistant  # AI conversation in the Master Owner's private chat
        )
        self._recent = RecentMessageIds()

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
        """A private chat. Deny by default: only the Master Owner, or a number named in
        AI_PRIVATE_ALLOW, gets any reply. Being a group admin gives no access here."""
        text = (event.text or "").strip()
        speaker = resolve_private_speaker(self._settings, event)
        if not speaker.can_receive_ai_reply:
            return
        has_file = event.message_type in {"image", "sticker", "audio"}
        if not text and not (has_file and self._assistant):
            return
        name = self._settings.agent_name
        command = parse_command(text, name) if text else None
        if command is not None and command.name != "help":
            return  # other commands do not work in private chats
        if command is not None or self._assistant is None:
            if self._limiter.allow(
                event.chat_id
            ):  # help, or the old greeting without AI
                self._send(
                    event,
                    replies.help_text(name) if command else replies.greeting(name),
                )
        else:
            self._ai_private(event, text, speaker)

    def _ai_private(self, event: IncomingEvent, text: str, speaker) -> None:
        if self._recent.already_seen(
            f"{event.chat_id}:{event.provider_message_id}"
            if event.provider_message_id
            else None
        ):
            return
        sender_key = jid_user(event.sender_id) or jid_user(event.chat_id)
        if not self._assistant.observe(event, sender_key=sender_key, role=speaker.role):
            return  # already handled (a duplicate delivery)
        if not self._limiter.allow(event.chat_id):
            return
        try:  # slow: the language model, and any download or transcription
            reply = self._assistant.respond(
                event,
                speaker,
                sender_key=sender_key,
                text=text or "(sent a file without any text; see the attached content)",
            )
        except Exception:
            logger.exception("router: AI reply failed")
            reply = None
        if reply is None:
            self._send(event, replies.trouble())
            return
        self._send(event, reply.text, reply.mentions or None)
        self._assistant.remember_reply(event.chat_id, reply.text)

    def _send(
        self, event: IncomingEvent, text: str, mentions: list[str] | None = None
    ) -> None:
        try:  # the caller has already counted this reply against the rate limit
            self._adapter.send_text(event.chat_id, text, mentions)
        except AdapterError as err:
            logger.warning("router: could not send the reply: %s", err)


def build_router(
    adapter: WhatsAppAdapter,
    settings: Settings,
    session_factory: sessionmaker,
    qa: QAService,
    assistant: AIAssistant | None = None,
    drive: DriveLibrary | None = None,
    knowledge: DriveKnowledge | None = None,
    admins: AdminChecker | None = None,
    solver: SolveService | None = None,
) -> MessageRouter:
    """Wire the router together. The webhook and the tests both use this."""
    limiter = SlidingWindowLimiter(MAX_REPLIES_PER_CHAT_PER_MINUTE, window_seconds=60)
    notice_limiter = SlidingWindowLimiter(
        MAX_NOTICES_PER_CHAT_PER_MINUTE, window_seconds=60
    )
    admins = admins or AdminChecker(adapter)
    groups = GroupHandler(
        adapter,
        settings,
        limiter,
        notice_limiter,
        session_factory,
        admins,
        qa,
        assistant,
        drive=drive,
        knowledge=knowledge,
        solver=solver,
    )
    return MessageRouter(adapter, settings, limiter, groups, assistant)