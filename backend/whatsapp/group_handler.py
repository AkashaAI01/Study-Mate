import logging
import re
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from backend.agent import replies
from backend.agent.academic_qa import QAService
from backend.agent.prompts import MAX_CHAT_CHARS, MAX_QUESTION_CHARS
from backend.config import Settings
from backend.core.identity import Speaker, resolve_group_speaker
from backend.core.logging import mask_id
from backend.core.pending import (
    MENU_TTL_SECONDS,
    PendingSelections,
    RecentMessageIds,
)
from backend.core.permissions import AdminChecker, is_owner
from backend.core.rate_limit import SlidingWindowLimiter
from backend.database import session_scope
from backend.materials.categories import (
    CATEGORY_LABELS,
    MAX_BOOK_CODES_PER_REQUEST,
    MENU_CHOICES,
    MaterialRequest,
    parse_material_request,
)
from backend.materials.drive import DriveError, file_extension
from backend.services import (
    group_service,
    group_timer,
    material_service,
    reminder_service,
)
from backend.services.ai_assistant import AIAssistant, is_addressed_to_ak
from backend.services.drive_knowledge import DriveKnowledge, IndexReport
from backend.services.drive_library import DriveLibrary, collect_files
from backend.services.material_service import MaterialInfo
from backend.services.personalized import is_personal_instruction
from backend.solver.service import KINDS as SOLVE_KINDS
from backend.solver.service import SolveService
from backend.whatsapp.adapter import AdapterError, Button, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent, jid_user

logger = logging.getLogger(__name__)

STICKER_WARNING_LIMIT = 5  # stickers and GIFs: the 5th warning removes the member
GROUPSTATUS_WARNING_LIMIT = 2  # group status posts: the 2nd warning removes the member
MANUAL_WARNING_LIMIT = 3  # !warn from an admin: the 3rd warning removes the member
RULE_LIMITS = {
    "sticker": STICKER_WARNING_LIMIT,
    "groupstatus": GROUPSTATUS_WARNING_LIMIT,
    "warn": MANUAL_WARNING_LIMIT,
}
AUTO_KICK_RULES = {"sticker", "groupstatus", "warn"}  # limits that remove the member
MAX_ANNOUNCEMENT_CHARS = (
    3900  # the adapter allows 4000 characters including the heading
)
TAGALL_COOLDOWN_SECONDS = 60
ON_WORDS = {"on", "start"}
OFF_WORDS = {"off", "stop"}
MAX_LIST_ITEMS = 30

ASK_PER_USER_PER_MINUTE = 3
ASK_PER_GROUP_PER_MINUTE = 10
FILES_PER_USER_PER_MINUTE = 3
CHAT_PER_USER_PER_MINUTE = 6
MAX_FILES_PER_REQUEST = 5  # one batch never floods the group with files
BATCH_TTL_SECONDS = 3 * 60  # how long the More / Stop buttons keep working
MAX_OPEN_BATCHES = 500  # file lists remembered at once (oldest are forgotten first)
REACT_OK = "✅"  # a command AK accepted
REACT_REFUSED = "❌"  # a command AK could not carry out (not allowed, wrong usage, ...)

# How the current message turned out, so handle() can react to it: "refused", "later"
# (the slow part reacts by itself, once it knows) or None. A ContextVar, so messages
# handled at the same moment in different threads never mix.
_OUTCOME: ContextVar[str | None] = ContextVar("group_outcome", default=None)


@dataclass
class FileBatch:
    """The files one person asked for, waiting to be sent five at a time."""

    chat_id: str
    actor: str
    book_code: str
    files: list
    sent: int = 0
    expires_at: float = 0.0
    busy: bool = False
    label: str = field(default="")
    owners: list = field(default_factory=list)  # the book code each file is listed under
    missing: list = field(default_factory=list)  # requested books that had no files
    multi: bool = False  # several books were asked for in one message

# Which setting column each rule uses, how its warning is worded, and its label.
RULES = {
    "sticker": ("sticker_protection", "Stickers and GIFs", "Sticker protection"),
    "groupstatus": (
        "group_status_protection",
        "Group status posts",
        "Group status protection",
    ),
}

Deferred = Callable[[], None] | None


@dataclass(frozen=True)
class Command:
    name: str
    args: tuple[str, ...] = ()


def _canonical(name: str, agent_name: str) -> str:
    return "ak" if name in {"bot", agent_name.lower()} else name


def parse_command(text: str, agent_name: str) -> Command | None:
    """Understand commands such as '!help', '!ak on', '!stickeroff' and 'AK start'.

    Admin actions start with '!'. The plain-words forms 'AK on', 'AK start',
    'AK off' and 'AK stop' also work, so the owner can just say them.
    """
    words = text.strip().split()
    if not words:
        return None

    first = words[0].lower()
    if (
        first == agent_name.lower()
        and len(words) == 2
        and words[1].lower() in ON_WORDS | OFF_WORDS
    ):
        return Command("ak", (words[1].lower(),))
    if not first.startswith("!"):
        return None

    name = first[1:]
    if not name:  # "! ak on"
        if len(words) < 2:
            return None
        name, words = words[1].lower(), words[1:]
    # Compact forms: !stickeron, !stickeroff, !groupstatuson, !akon, !botoff, !askon
    match = re.fullmatch(
        r"(sticker|groupstatus|ak|bot|ask|chat|dailyreminder)(on|off|start|stop)", name
    )
    if match:
        return Command(_canonical(match.group(1), agent_name), (match.group(2),))
    return Command(_canonical(name, agent_name), tuple(w.lower() for w in words[1:]))


def rest_of_command(text: str) -> str:
    """Everything after the command word, exactly as typed ('!ask What is RAG?' -> 'What is RAG?')."""
    match = re.match(r"^\s*!\s*\S+\s*(.*)$", text, flags=re.DOTALL)
    return match.group(1).strip() if match else ""


def safe_filename(title: str, extension: str = ".pdf") -> str:
    """A safe name for the file as WhatsApp shows it: `title` cleaned, plus its extension."""
    cleaned = re.sub(r"[^\w .+()&-]", "", title, flags=re.UNICODE)
    cleaned = re.sub(r"\.{2,}", ".", cleaned).strip(" .")[:80] or "file"
    return f"{cleaned}{extension}"


def split_book_code(text: str) -> tuple[str | None, str]:
    """'CS301 what is a pointer?' -> ('CS301', 'what is a pointer?').
    The first word counts as a book code only if it looks like one (it must contain a
    digit, so ordinary words are never mistaken for a code)."""
    first, _, rest = text.strip().partition(" ")
    code = material_service.normalize_book_code(first)
    if code is None or not any(ch.isdigit() for ch in code):
        return None, text.strip()
    return code, rest.strip()


class GroupHandler:
    """Everything AK does inside a WhatsApp group.

    Safe by default: a group is ignored until the owner turns AK on, every
    switch starts OFF, only the owner controls AK itself and question answering,
    and only group admins (or the owner) give commands that change the group.
    """

    def __init__(
        self,
        adapter: WhatsAppAdapter,
        settings: Settings,
        limiter: SlidingWindowLimiter,
        notice_limiter: SlidingWindowLimiter,
        session_factory: sessionmaker,
        admins: AdminChecker,
        qa: QAService,
        assistant: AIAssistant | None = None,
        pending: PendingSelections | None = None,
        recent: RecentMessageIds | None = None,
        drive: DriveLibrary | None = None,
        knowledge: DriveKnowledge | None = None,
        solver: SolveService | None = None,
    ):
        self._solver = solver  # !solve; None = not available
        self._adapter = adapter
        self._settings = settings
        self._limiter = limiter  # replies to ordinary members
        self._notice_limiter = (
            notice_limiter  # admin answers, warnings, answers to questions
        )
        self._sessions = session_factory
        self._admins = admins
        self._qa = qa
        self._ask_user = SlidingWindowLimiter(ASK_PER_USER_PER_MINUTE, 60)
        self._ask_group = SlidingWindowLimiter(ASK_PER_GROUP_PER_MINUTE, 60)
        self._files_user = SlidingWindowLimiter(FILES_PER_USER_PER_MINUTE, 60)
        self._assistant = (
            assistant  # AK AI Chat; None means the feature is not available
        )
        self._chat_user = SlidingWindowLimiter(CHAT_PER_USER_PER_MINUTE, 60)
        self._pending = pending or PendingSelections()  # !notes menus waiting for 1/2/3
        self._recent = recent or RecentMessageIds()  # duplicate protection
        self._drive = drive  # study materials from Google Drive; None = not connected
        self._knowledge = (
            knowledge  # !ask answers from Drive books; None = old behaviour
        )
        self._tagall_limiter = SlidingWindowLimiter(1, TAGALL_COOLDOWN_SECONDS)
        self._now = group_timer.local_now  # tests replace this clock
        self._clock = time.monotonic  # for the More / Stop buttons; tests replace it
        self._batches: dict[tuple[str, str], FileBatch] = {}
        self._sending: set[tuple[str, str]] = set()  # who is being sent files right now
        self._batch_lock = threading.Lock()

    # -- small helpers ------------------------------------------------
    @property
    def _name(self) -> str:
        return self._settings.agent_name

    def _say(
        self,
        event: IncomingEvent,
        text: str,
        mentions: list[str] | None = None,
        *,
        notice: bool = False,
    ) -> None:
        """Send a reply, unless this chat has already had too many lately.
        Enforcement warnings and answers have their own, larger allowance, so a
        burst of violations can never swallow the alert that tells admins."""
        limiter = self._notice_limiter if notice else self._limiter
        if not limiter.allow(event.chat_id):
            logger.warning(
                "group: rate limit reached for chat=%s", mask_id(event.chat_id)
            )
            return
        try:
            self._adapter.send_text(event.chat_id, text, mentions)
        except AdapterError as err:
            logger.warning("group: could not send the reply: %s", err)

    def _ack(
        self, event: IncomingEvent, text: str, mentions: list[str] | None = None
    ) -> None:
        """Answer a command that an admin (or the owner) was allowed to give."""
        self._say(event, text, mentions, notice=True)

    def _refuse(
        self,
        event: IncomingEvent,
        text: str,
        mentions: list[str] | None = None,
        *,
        notice: bool = False,
    ) -> None:
        """Answer a command AK could not carry out (not allowed, wrong usage, ...).
        The command message then gets a ❌ instead of a ✅."""
        _OUTCOME.set("refused")
        self._say(event, text, mentions, notice=notice)

    def _refuse_ack(
        self, event: IncomingEvent, text: str, mentions: list[str] | None = None
    ) -> None:
        self._refuse(event, text, mentions, notice=True)

    def _react(self, event: IncomingEvent, emoji: str) -> None:
        """Put an emoji on the member's message (the ✅ the screenshots show). It is
        only a signal, so a failure is logged and never stops the command."""
        if not event.provider_message_id:
            return
        try:
            self._adapter.react(
                event.chat_id, event.provider_message_id, emoji, event.raw_participant
            )
        except AdapterError as err:
            logger.warning("group: could not react: %s", err)

    @staticmethod
    def _sender_ids(event: IncomingEvent) -> list[str | None]:
        return [event.sender_id, event.sender_alt_id, event.raw_participant]

    @staticmethod
    def _actor(event: IncomingEvent) -> str:
        return jid_user(event.sender_id or event.raw_participant)

    @staticmethod
    def _target_id(event: IncomingEvent) -> str | None:
        """Who a command is about: the first @mention, or the author of the replied-to message."""
        return event.mentioned_ids[0] if event.mentioned_ids else event.quoted_sender_id

    def _is_owner(self, event: IncomingEvent) -> bool:
        return is_owner(self._settings.owner_number, self._sender_ids(event))

    def _may_manage(self, event: IncomingEvent) -> bool:
        return self._is_owner(event) or self._admins.is_admin(
            event.chat_id, self._sender_ids(event)
        )

    def _safe_bot_ids(self) -> list[str]:
        try:
            return self._adapter.bot_ids()
        except AdapterError as err:
            logger.warning("could not read the bot's own IDs: %s", err)
            return []

    # -- entry point ---------------------------------------------------
    def handle(self, event: IncomingEvent) -> None:
        text = (event.text or "").strip()
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        if bots & {jid_user(i) for i in self._sender_ids(event)}:
            return  # loop prevention: never react to our own messages
        command = parse_command(text, self._name)
        if command is None and text.lower() in {"more", "stop"} and self._has_batch(event):
            # "type more": only for someone whose file list is waiting, so the ordinary
            # word "more" in a chat is never mistaken for a command.
            command = Command(text.lower())

        _OUTCOME.set(None)
        acted = False  # AK recognised the command and the group has AK switched on
        deferred: Deferred = None
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, event.chat_id)

            # AI Chat: AK UNDERSTANDS every member's message (it is remembered), but it
            # only ANSWERS the Master Owner and this group's admins (decided here, in code).
            speaker: Speaker | None = None
            member = ""
            duplicate = False
            if (
                setting.bot_enabled
                and setting.chat_enabled
                and self._assistant is not None
                and command is None
                and event.message_type != "group_status"
            ):
                speaker = resolve_group_speaker(self._settings, self._admins, event)
                member = self._member_key(event)
                duplicate = not self._assistant.observe(
                    event, sender_key=member, role=speaker.role, session=session
                )

            if (
                setting.bot_enabled
                and self._solver is not None
                and event.message_type == "document"
            ):
                self._solver.note_document(event)  # so !solve can find the latest file

            if command and command.name == "ak":
                # only a real on / off request gets an emoji ("!ak" alone does nothing)
                acted = bool(command.args) and command.args[0] in ON_WORDS | OFF_WORDS
                self._power(event, command, session)
            elif not setting.bot_enabled:
                pass  # deny by default: stay silent in groups where AK is off
            elif event.message_type in {"sticker", "gif"}:
                self._enforce(event, session, "sticker")
            elif event.message_type == "group_status":
                self._enforce(event, session, "groupstatus")
            elif command is None:
                deferred = self._plain_message(
                    event, text, session, speaker, member, duplicate
                )
            else:
                handler = {
                    "help": self._help,
                    "status": self._status,
                    "sticker": self._rule_switch,
                    "groupstatus": self._rule_switch,
                    "resetwarn": self._resetwarn,
                    "warn": self._warn,
                    "showwarn": self._showwarn,
                    "showallwarn": self._showallwarn,
                    "kick": self._kick,
                    "add": self._add,
                    "open": self._open_close,
                    "close": self._open_close,
                    "ask": self._ask,
                    "solve": self._solve,
                    "chat": self._chat_switch,
                    "grouptimer": self._grouptimer,
                    "dailyreminder": self._dailyreminder,
                    "tagall": self._tagall,
                    "notes": self._notes_menu,
                    "handouts": self._material_command,
                    "midterm": self._material_command,
                    "finalterm": self._material_command,
                    "assignments": self._material_command,
                    "assignment": self._material_command,
                    "more": self._more,
                    "stop": self._stop,
                }.get(command.name)
                if handler:
                    acted = True
                    deferred = handler(event, command, session)
        # Every command AK understood gets an emoji on the member's message: ✅ when it
        # worked, ❌ when it was refused. (File requests react by themselves, once the
        # library has answered, so a missing book never gets a ✅.)
        if acted and _OUTCOME.get() != "later":
            self._react(event, REACT_REFUSED if _OUTCOME.get() == "refused" else REACT_OK)
        # Slow work (the AI model, sending files) runs after the database session is closed,
        # so the database is never kept busy while we wait for the network.
        if deferred:
            deferred()

    # -- owner-only switches ---------------------------------------------
    def _power(self, event: IncomingEvent, command: Command, session: Session) -> None:
        action = command.args[0] if command.args else ""
        if action not in ON_WORDS | OFF_WORDS:
            return
        if not self._is_owner(event):
            self._refuse(event, replies.ONLY_OWNER)
            return
        setting = group_service.get_setting(session, event.chat_id)
        turning_on = action in ON_WORDS
        if setting.bot_enabled == turning_on:
            self._ack(event, replies.already(self._name, turning_on))
            return
        setting.bot_enabled = turning_on
        group_service.log_audit(
            session,
            event.chat_id,
            self._actor(event),
            f"bot_{'on' if turning_on else 'off'}",
        )
        self._ack(
            event,
            replies.bot_on(self._name) if turning_on else replies.bot_off(self._name),
        )

    def _ask_switch(self, event: IncomingEvent, action: str, session: Session) -> None:
        if not self._is_owner(event):
            self._refuse(event, replies.ONLY_OWNER)
            return
        setting = group_service.get_setting(session, event.chat_id)
        turning_on = action in ON_WORDS
        setting.ask_enabled = turning_on
        group_service.log_audit(
            session,
            event.chat_id,
            self._actor(event),
            f"ask_{'on' if turning_on else 'off'}",
        )
        self._ack(
            event,
            replies.ask_on() if turning_on else replies.ask_switched_off(),
        )

    # -- information -------------------------------------------------------
    def _help(self, event: IncomingEvent, command: Command, session: Session) -> None:
        self._say(event, replies.help_text(self._name))

    def _status(self, event: IncomingEvent, command: Command, session: Session) -> None:
        setting = group_service.get_setting(session, event.chat_id)
        self._say(
            event,
            replies.status(
                self._name,
                bool(setting.ask_enabled),
                bool(setting.sticker_protection),
                bool(setting.group_status_protection),
                self._admins.bot_is_admin(event.chat_id),
                bool(setting.chat_enabled),
            ),
        )

    # -- rule switches (stickers, group status) -------------------------
    def _rule_switch(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        column, noun, label = RULES[command.name]
        action = command.args[0] if command.args else ""
        if action not in {"on", "off"}:
            self._refuse(event, replies.rule_usage(command.name))
            return
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        setattr(setting, column, action == "on")
        group_service.log_audit(
            session, event.chat_id, self._actor(event), f"{command.name}_{action}"
        )
        if action == "off":
            self._ack(event, replies.rule_off(label, noun))
        else:
            self._ack(
                event,
                replies.rule_on(label, noun, self._admins.bot_is_admin(event.chat_id)),
            )

    def _enforce(self, event: IncomingEvent, session: Session, kind: str) -> None:
        column, noun, _ = RULES[kind]
        setting = group_service.get_setting(session, event.chat_id)
        if not getattr(setting, column):
            return  # OFF: allowed, nothing is deleted
        if self._may_manage(event):
            return  # admins and the owner are exempt
        if not self._admins.bot_is_admin(event.chat_id):
            logger.warning(
                "%s rule: bot is not admin in chat=%s, cannot delete",
                kind,
                mask_id(event.chat_id),
            )
            return
        if not event.provider_message_id:
            return

        member = self._admins.member_key(event.chat_id, self._sender_ids(event))
        try:
            self._adapter.delete_message(
                event.chat_id, event.provider_message_id, event.raw_participant
            )
        except AdapterError as err:
            logger.warning("%s rule: could not delete: %s", kind, err)
            group_service.log_audit(
                session, event.chat_id, "AK", f"delete_{kind}", member, outcome="failed"
            )
            return

        count = group_service.add_warning(session, event.chat_id, member, kind)
        group_service.log_audit(session, event.chat_id, "AK", f"delete_{kind}", member)
        who = event.raw_participant or event.sender_id
        if not who:
            return
        limit = RULE_LIMITS[kind]
        if kind == "groupstatus":  # its own warning text, with its own counter
            text = replies.groupstatus_warning(jid_user(who), min(count, limit), limit)
        else:
            text = replies.warning(jid_user(who), noun, min(count, limit), limit)
        self._say(event, text, [who], notice=True)
        if kind in AUTO_KICK_RULES and count >= limit:
            # Also retried on a later violation if an earlier removal failed.
            self._auto_kick(event, session, member, who, limit, kind)
        elif count == limit:
            self._say(
                event,
                replies.warning_limit(jid_user(who), limit),
                [who],
                notice=True,
            )

    def _auto_kick(
        self,
        event: IncomingEvent,
        session: Session,
        member: str,
        who: str,
        limit: int,
        kind: str = "sticker",
        ids: list[str | None] | None = None,
    ) -> None:
        """The member reached the warning limit: remove them, or tell the admins why not.
        `ids` says who that is; by default it is the sender of the event (a sticker or
        status post), for !warn it is the warned member."""
        audit_action = "autokick" if kind == "sticker" else f"autokick_{kind}"
        person = self._admins.find_member(event.chat_id, ids or self._sender_ids(event))
        if person is None:
            return  # they already left the group
        reason = None
        their_ids = self._admins.person_users(person)
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        if their_ids & bots or person.get("admin"):
            reason = "protected"
        elif is_owner(self._settings.owner_number, list(their_ids)):
            reason = "protected"
        else:
            try:
                results = self._adapter.remove_member(event.chat_id, person["id"])
            except AdapterError as err:
                logger.warning("auto-kick: could not remove: %s", err)
                reason = "adapter error"
            else:
                status = str(results[0].get("status", "?")) if results else "?"
                if not status.startswith("2"):
                    reason = f"refused {status}"
        if reason is None:
            group_service.reset_warnings(session, event.chat_id, member, kind)
            group_service.log_audit(session, event.chat_id, "AK", audit_action, member)
            self._say(
                event,
                replies.autokick_done(jid_user(who), limit, kind),
                [who],
                notice=True,
            )
            return
        group_service.log_audit(
            session,
            event.chat_id,
            "AK",
            audit_action,
            member,
            outcome=f"failed: {reason}",
        )
        admins = self._admins.admin_ids(event.chat_id, exclude=self._safe_bot_ids())
        self._say(
            event,
            replies.autokick_failed(
                jid_user(who), limit, [jid_user(a) for a in admins], kind
            ),
            [who, *admins],
            notice=True,
        )

    def _warn(self, event: IncomingEvent, command: Command, session: Session) -> None:
        """!warn @member (or reply to their message): one warning; the 3rd removes them."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._refuse_ack(event, replies.need_target("warn"))
            return
        person = self._admins.find_member(event.chat_id, [target])
        if person is None:
            self._refuse_ack(event, replies.member_not_found())
            return
        their_ids = self._admins.person_users(person)
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        if (
            their_ids & bots
            or person.get("admin")
            or is_owner(self._settings.owner_number, list(their_ids))
        ):
            self._refuse_ack(event, replies.cannot_warn())
            return

        key = self._admins.member_key(event.chat_id, [target])
        who = person["id"]
        limit = RULE_LIMITS["warn"]
        count = group_service.add_warning(session, event.chat_id, key, "warn")
        group_service.log_audit(session, event.chat_id, self._actor(event), "warn", key)
        self._ack(
            event,
            replies.manual_warning(jid_user(who), min(count, limit), limit),
            [who],
        )
        if count >= limit:
            # Also retried on a later !warn if an earlier removal failed.
            self._auto_kick(event, session, key, who, limit, "warn", [target])

    def _showwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!showwarn @member: every warning of one member (stickers, status, !warn)."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._refuse_ack(event, replies.need_target("showwarn"))
            return
        key = self._admins.member_key(event.chat_id, [target])
        counts = group_service.member_warnings(session, event.chat_id, key)
        if counts:
            text = replies.member_warnings(jid_user(target), counts, RULE_LIMITS)
        else:
            text = replies.no_warnings_for(jid_user(target))
        self._ack(event, text, [target])

    def _showallwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!showallwarn: everyone in this group who has at least one warning."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        everyone = group_service.group_warnings(session, event.chat_id)
        if not everyone:
            self._ack(event, replies.no_warnings_in_group())
            return
        ordered = sorted(
            everyone.items(), key=lambda item: (-sum(item[1].values()), item[0])
        )
        shown, hidden = ordered[:MAX_LIST_ITEMS], len(ordered) - MAX_LIST_ITEMS
        rows: list[tuple[str, dict[str, int]]] = []
        mentions: list[str] = []
        for key, counts in shown:
            person = self._admins.find_member(event.chat_id, [key])
            if person is not None and person.get("id"):
                mentions.append(person["id"])
                rows.append((f"@{jid_user(person['id'])}", counts))
            else:  # they left the group: show the number, nobody to notify
                rows.append((f"+{key} (left the group)", counts))
        self._ack(event, replies.all_warnings(rows, max(hidden, 0)), mentions)

    def _resetwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._refuse_ack(event, replies.need_target("resetwarn"))
            return
        key = self._admins.member_key(event.chat_id, [target])
        group_service.reset_warnings(session, event.chat_id, key)
        group_service.log_audit(
            session, event.chat_id, self._actor(event), "resetwarn", key
        )
        self._ack(event, replies.warnings_cleared(jid_user(target)), [target])

    # -- members ---------------------------------------------------------------
    def _kick(self, event: IncomingEvent, command: Command, session: Session) -> None:
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._refuse_ack(event, replies.need_target("kick"))
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._refuse_ack(event, replies.NEED_ADMIN)
            return
        person = self._admins.find_member(event.chat_id, [target])
        if person is None:
            self._ack(event, "🔎 I cannot find that member in this group.")
            return

        their_ids = self._admins.person_users(person)
        if their_ids & {jid_user(i) for i in self._safe_bot_ids()}:
            self._ack(event, "🚫 I cannot remove myself.")
            return
        if is_owner(self._settings.owner_number, list(their_ids)):
            self._ack(event, "🚫 I will not remove my owner.")
            return
        if person.get("admin"):
            self._ack(
                event,
                "🚫 I cannot remove another group admin. Remove their admin role first.",
            )
            return

        key = self._admins.member_key(event.chat_id, [target])
        try:
            results = self._adapter.remove_member(event.chat_id, person["id"])
        except AdapterError as err:
            logger.warning("kick: could not remove: %s", err)
            group_service.log_audit(
                session,
                event.chat_id,
                self._actor(event),
                "kick",
                key,
                outcome="failed",
            )
            self._ack(
                event,
                "⚠️ I could not remove them. Please try again, or remove them by hand.",
            )
            return

        status = str(results[0].get("status", "?")) if results else "?"
        if status.startswith("2"):
            group_service.reset_warnings(session, event.chat_id, key)
            group_service.log_audit(
                session, event.chat_id, self._actor(event), "kick", key
            )
            self._ack(event, replies.removed(jid_user(target)), [target])
        else:
            group_service.log_audit(
                session,
                event.chat_id,
                self._actor(event),
                "kick",
                key,
                outcome=f"refused {status}",
            )
            self._ack(event, f"⚠️ WhatsApp did not remove them (code {status}).")

    def _add(self, event: IncomingEvent, command: Command, session: Session) -> None:
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        digits = "".join(ch for ch in " ".join(command.args) if ch.isdigit())
        if not 8 <= len(digits) <= 15 or digits.startswith("0"):
            self._refuse_ack(event, replies.add_usage())
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._refuse_ack(event, replies.NEED_ADMIN)
            return

        target = f"***{digits[-4:]}"
        try:
            results = self._adapter.add_member(event.chat_id, digits)
        except AdapterError as err:
            logger.warning("add: could not add: %s", err)
            group_service.log_audit(
                session,
                event.chat_id,
                self._actor(event),
                "add",
                target,
                outcome="failed",
            )
            self._ack(
                event, "⚠️ I could not add them. Please try again, or add them by hand."
            )
            return

        status = str(results[0].get("status", "?")) if results else "?"
        group_service.log_audit(
            session,
            event.chat_id,
            self._actor(event),
            "add",
            target,
            outcome="ok" if status.startswith("2") else f"refused {status}",
        )
        if status.startswith("2"):
            self._ack(event, replies.added())
        elif status == "409":
            self._ack(event, "ℹ️ That person is already in this group.")
        else:
            self._ack(
                event,
                f"⚠️ WhatsApp did not add them directly (code {status}). They may need to be invited "
                "with the group link, or their privacy settings do not allow being added.",
            )

    def _open_close(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._refuse_ack(event, replies.NEED_ADMIN)
            return
        closing = command.name == "close"
        try:
            self._adapter.set_group_closed(event.chat_id, closing)
        except AdapterError as err:
            logger.warning("open/close: failed: %s", err)
            self._ack(
                event, "⚠️ I could not change the group setting. Please try again."
            )
            return
        group_service.log_audit(
            session, event.chat_id, self._actor(event), command.name
        )
        self._ack(event, replies.group_closed() if closing else replies.group_opened())

    # -- daily group timer --------------------------------------------------------------
    def _grouptimer(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!grouptimer on | off | status | close HH:MM | open HH:MM (owner and admins)."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        close = setting.timer_close or group_timer.DEFAULT_CLOSE
        open_ = setting.timer_open or group_timer.DEFAULT_OPEN
        now = self._now()
        args = command.args
        action = args[0] if args else ""
        enabled = bool(setting.timer_enabled)

        if action == "status" and len(args) == 1:
            self._ack(
                event,
                replies.timer_status(
                    enabled,
                    close,
                    open_,
                    now.strftime("%H:%M"),
                    self._admins.bot_is_admin(event.chat_id),
                ),
            )
        elif action in {"on", "off"} and len(args) == 1:
            setting.timer_enabled = action == "on"
            # Remember what the group SHOULD be right now, so switching the timer on never
            # opens or closes the group by surprise: it acts at the next scheduled time.
            setting.timer_phase = (
                group_timer.current_phase(close, open_, now) if action == "on" else ""
            )
            setting.timer_failures = 0
            group_service.log_audit(
                session, event.chat_id, self._actor(event), f"grouptimer_{action}"
            )
            self._ack(
                event,
                replies.timer_on(close, open_, self._admins.bot_is_admin(event.chat_id))
                if action == "on"
                else replies.timer_off(),
            )
        elif action in {"close", "open"} and len(args) == 2:
            value = group_timer.parse_time(args[1])
            if value is None:
                self._refuse_ack(event, replies.timer_usage())
                return
            if value == (open_ if action == "close" else close):
                self._refuse_ack(event, replies.timer_same_time())
                return
            if action == "close":
                setting.timer_close, close = value, value
            else:
                setting.timer_open, open_ = value, value
            if enabled:  # a new time never triggers an immediate close or open
                setting.timer_phase = group_timer.current_phase(close, open_, now)
            group_service.log_audit(
                session,
                event.chat_id,
                self._actor(event),
                f"grouptimer_{action}",
                value,
            )
            self._ack(event, replies.timer_time_set(action, value, enabled))
        else:
            self._refuse_ack(event, replies.timer_usage())

    # -- daily Ayat / Dua reminders -----------------------------------------------------
    def _dailyreminder(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!dailyreminder on | off | status (owner and admins)."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        args = command.args
        action = args[0] if len(args) == 1 else ""
        action = "on" if action in ON_WORDS else "off" if action in OFF_WORDS else action
        if action not in {"on", "off", "status"}:
            self._refuse_ack(event, replies.reminder_usage())
            return
        setting = group_service.get_setting(session, event.chat_id)
        enabled = bool(setting.reminder_enabled)
        night, morning = reminder_service.NIGHT_TIME, reminder_service.MORNING_TIME
        now = self._now()

        if action == "status":
            self._ack(
                event,
                replies.reminder_status(enabled, night, morning, now.strftime("%H:%M")),
            )
        elif (action == "on") == enabled:
            self._ack(event, replies.reminder_already(enabled))
        elif action == "on":
            setting.reminder_enabled = True
            reminder_service.skip_passed_slots(setting, now)  # never a surprise message
            group_service.log_audit(
                session, event.chat_id, self._actor(event), "dailyreminder_on"
            )
            self._ack(event, replies.reminder_on(night, morning))
        else:
            setting.reminder_enabled = False
            group_service.log_audit(
                session, event.chat_id, self._actor(event), "dailyreminder_off"
            )
            self._ack(event, replies.reminder_off())

    # -- announcements to everyone ---------------------------------------------------
    def _tagall(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> Deferred:
        """!tagall <text>: the heading and the text are visible; everybody is notified
        through hidden mentions, so no names or numbers appear."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return None
        text = rest_of_command(
            event.text or ""
        )  # exactly as typed: case, Urdu, line breaks
        if not text:
            self._refuse_ack(event, replies.tagall_usage())
            return None
        if len(text) > MAX_ANNOUNCEMENT_CHARS:
            self._refuse_ack(event, replies.tagall_too_long(MAX_ANNOUNCEMENT_CHARS))
            return None
        if not self._tagall_limiter.allow(event.chat_id):
            self._refuse_ack(event, replies.tagall_wait())
            return None
        actor = self._actor(event)
        return lambda: self._finish_tagall(event, text, actor)

    def _finish_tagall(self, event: IncomingEvent, text: str, actor: str) -> None:
        members = self._admins.member_ids(event.chat_id, exclude=self._safe_bot_ids())
        outcome = "ok"
        if not members:  # unreadable member list, or nobody to tell
            outcome = "failed: no member list"
        else:
            try:
                self._adapter.send_text(
                    event.chat_id, replies.announcement(text), hidden_mentions=members
                )
            except AdapterError as err:
                logger.warning("tagall: could not send: %s", err)
                outcome = "failed: send"
        with session_scope(self._sessions) as session:
            group_service.log_audit(
                session,
                event.chat_id,
                actor,
                "tagall",
                str(len(members or [])),
                outcome,
            )
        if outcome != "ok":
            self._refuse_ack(event, replies.tagall_failed())

    # -- GDB and assignment solver ------------------------------------------------
    def _solve(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> Deferred:
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return None
        rest = rest_of_command(event.text or "")
        words = rest.split(maxsplit=1)
        kind = words[0].lower() if words else ""
        if self._solver is None or kind not in SOLVE_KINDS:
            self._refuse_ack(event, replies.solve_usage())
            return None
        typed = words[1].strip() if len(words) > 1 else ""
        _OUTCOME.set("later")  # the solver reacts by itself: ⏳, then ✅ or ❌

        def begin() -> None:
            refusal = self._solver.start(event, kind, typed)
            if refusal:
                self._react(event, REACT_REFUSED)
                self._say(event, refusal, notice=True)

        return begin

    # -- questions ----------------------------------------------------------------
    def _ask(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> Deferred:
        rest = rest_of_command(event.text or "")
        switch_words = ON_WORDS | OFF_WORDS
        if rest.lower() in switch_words:  # "!ask on"
            action = rest.lower()
        elif not rest and command.args and command.args[0] in switch_words:  # "!askon"
            action = command.args[0]
        else:
            action = ""
        if action:
            self._ask_switch(event, action, session)
            return None
        setting = group_service.get_setting(session, event.chat_id)
        if not setting.ask_enabled:
            self._refuse(event, replies.ask_off())
            return None
        if not rest:
            self._refuse(
                event,
                replies.ask_needs_book_code()
                if self._knowledge
                else replies.ask_usage(),
            )
            return None
        if len(rest) > MAX_QUESTION_CHARS:
            self._refuse(event, replies.ask_too_long(MAX_QUESTION_CHARS))
            return None
        user = f"{event.chat_id}:{self._actor(event)}"
        if not (self._ask_user.allow(user) and self._ask_group.allow(event.chat_id)):
            self._refuse(event, replies.SLOW_DOWN)
            return None

        if self._knowledge is not None:  # answer from the Google Drive books
            book_code, question = split_book_code(rest)
            if book_code is None or not question:
                self._refuse(event, replies.ask_needs_book_code())
                return None
            return lambda: self._finish_drive_ask(event, book_code, question)

        hits = self._qa.retrieve(
            session, event.chat_id, rest
        )  # database work, done inside the session
        return lambda: self._finish_ask(event, rest, hits)

    def _finish_ask(self, event: IncomingEvent, question: str, hits: list) -> None:
        result = self._qa.answer(
            question, hits
        )  # the slow part: waits for the AI model
        if result.status == "answered":
            sources = [(s.number, s.title, s.page) for s in result.sources]
            self._say(event, replies.answer(result.text, sources), notice=True)
        elif result.status == "not_found":
            self._say(event, replies.not_found(), notice=True)
        else:
            self._say(event, replies.trouble(), notice=True)

    def _finish_drive_ask(
        self, event: IncomingEvent, book_code: str, question: str
    ) -> None:
        """Answer from the book's Drive files. The first question about a book reads its
        PDFs (slow); later ones reuse what was read."""
        try:
            docs = self._knowledge.documents(book_code)  # network
            if not docs:
                self._say(event, replies.ask_no_book(book_code), notice=True)
                return
            pending = self._knowledge.pending(docs)
            report = IndexReport()
            if pending:
                self._say(
                    event, replies.ask_reading(book_code, len(pending)), notice=True
                )
                report = self._knowledge.index(pending)
        except DriveError as err:
            logger.warning("drive: could not prepare an answer: %s", err)
            self._say(event, replies.drive_unavailable(), notice=True)
            return
        for name, reason in report.failed:
            logger.info("ask: skipped a Drive file (%s): %s", name, reason)
        ids = self._knowledge.searchable_ids(docs)
        if not ids:
            self._say(event, replies.ask_unreadable(book_code), notice=True)
            return
        hits = self._qa.retrieve_from(ids, question)
        result = self._qa.answer(question, hits)  # the slow part: the AI model
        footer = (
            "\n\n" + replies.ask_still_reading(report.remaining)
            if report.remaining
            else ""  # some files were not read yet: say so, especially if nothing was found
        )
        if result.status == "answered":
            sources = [(s.number, s.title, s.page) for s in result.sources]
            self._say(event, replies.answer(result.text, sources) + footer, notice=True)
        elif result.status == "not_found":
            self._say(event, replies.not_found() + footer, notice=True)
        else:
            self._say(event, replies.trouble(), notice=True)

    # -- AK AI Chat -----------------------------------------------------------
    def _member_key(self, event: IncomingEvent) -> str:
        return self._admins.member_key(event.chat_id, self._sender_ids(event))

    def _chat_switch(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!chat on | off | status: the Master Owner and this group's admins, per group."""
        if not self._may_manage(event):
            self._refuse(event, replies.ONLY_ADMINS)
            return
        action = command.args[0] if len(command.args) == 1 else ""
        setting = group_service.get_setting(session, event.chat_id)
        if action == "status":
            assistant = self._assistant
            self._ack(
                event,
                replies.chat_status(
                    bool(setting.chat_enabled),
                    bool(assistant and assistant.vision_enabled),
                    bool(assistant and assistant.voice_enabled),
                    self._settings.chat_retention_days,
                ),
            )
            return
        if action not in ON_WORDS | OFF_WORDS:
            self._refuse(event, replies.chat_usage())
            return
        turning_on = action in ON_WORDS
        if bool(setting.chat_enabled) == turning_on:
            self._ack(event, replies.chat_already(turning_on))
            return
        setting.chat_enabled = turning_on
        group_service.log_audit(
            session,
            event.chat_id,
            self._actor(event),
            f"chat_{'on' if turning_on else 'off'}",
        )
        self._ack(event, replies.chat_on() if turning_on else replies.chat_off())

    def _plain_message(
        self,
        event: IncomingEvent,
        text: str,
        session: Session,
        speaker: Speaker | None = None,
        member: str = "",
        duplicate: bool = False,
    ) -> Deferred:
        """An ordinary (non-command) message: a reply to the !notes menu, or, if the
        speaker is the Master Owner or a group admin and talks TO AK, an AI answer.
        Everyone else gets silence: no greeting, no answer."""
        if event.message_type == "text" and text:
            message_key = (
                f"{event.chat_id}:{event.provider_message_id}"
                if event.provider_message_id
                else None
            )
            if self._recent.already_seen(message_key):
                return None  # WhatsApp delivered this message twice
            menu_user = member or self._member_key(event)
            if text in MENU_CHOICES and self._pending.has(event.chat_id, menu_user):
                book_code = self._pending.take(event.chat_id, menu_user)
                if book_code:
                    return self._fetch_materials(
                        event, session, MENU_CHOICES[text], book_code
                    )
            request = parse_material_request(text)
            if request is not None:
                return self._request_materials(event, session, request)
        if duplicate or speaker is None or not text:
            return None
        if not speaker.can_receive_ai_reply:  # the one gate in front of every AI answer
            return None
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        if not (
            is_addressed_to_ak(event, text, bots, self._name)
            or is_personal_instruction(event, text, bots)
        ):
            return None  # AK does not answer everything: only when it is addressed
        return self._ai_reply(event, text, speaker, member)

    def _request_materials(
        self, event: IncomingEvent, session: Session, request: MaterialRequest
    ) -> Deferred:
        """A plain-words request ("CS101 midterm"): the same as the matching command."""
        if len(request.codes) > MAX_BOOK_CODES_PER_REQUEST:
            self._react(event, REACT_REFUSED)
            self._say(event, replies.too_many_books(MAX_BOOK_CODES_PER_REQUEST), notice=True)
            return None
        category = material_service.COMMAND_CATEGORY[request.command]
        deferred = self._fetch_materials(event, session, category, request.codes)
        if deferred is None:  # drive not connected, or too many requests: no check mark
            self._react(event, REACT_REFUSED)
        return deferred

    def _ai_reply(
        self, event: IncomingEvent, text: str, speaker: Speaker, member: str
    ) -> Deferred:
        if len(text) > MAX_CHAT_CHARS:
            self._refuse(event, replies.chat_too_long(MAX_CHAT_CHARS))
            return None
        key = f"{event.chat_id}:{member}"
        if not self._chat_user.allow(key):
            self._refuse(event, replies.SLOW_DOWN)
            return None
        return lambda: self._finish_ai(event, text, speaker, member)

    def _finish_ai(
        self, event: IncomingEvent, text: str, speaker: Speaker, member: str
    ) -> None:
        try:  # the slow part: downloads, the vision model and the language model
            reply = self._assistant.respond(
                event, speaker, sender_key=member, text=text
            )
        except Exception:
            logger.exception("AI reply failed")
            reply = None
        if reply is None:
            self._say(event, replies.trouble(), notice=True)
            return
        self._say(event, reply.text, reply.mentions or None, notice=True)
        self._assistant.remember_reply(event.chat_id, reply.text)

    # -- study materials ---------------------------------------------------------
    @staticmethod
    def _book_code_args(command: Command) -> tuple[str, ...]:
        """'!midterm files CS101' and '!midterm CS101' both mean the code CS101."""
        args = command.args
        if command.name in {"midterm", "finalterm"} and args and args[0] == "files":
            args = args[1:]
        return args

    def _notes_menu(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        """!notes <book code>: show the numbered menu and remember who must answer it."""
        args = self._book_code_args(command)
        if len(args) != 1:
            self._refuse(event, replies.notes_usage())
            return
        code = material_service.normalize_book_code(args[0])
        if code is None:
            self._refuse(event, replies.invalid_book_code())
            return
        self._pending.set(event.chat_id, self._member_key(event), code)
        self._say(event, replies.notes_menu(code, MENU_TTL_SECONDS // 60))

    def _material_command(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> Deferred:
        """!handouts / !midterm files / !finalterm files / !assignments <book code>."""
        args = self._book_code_args(command)
        if not args:
            usage = "assignments" if command.name == "assignment" else command.name
            self._refuse(event, replies.material_usage(usage))
            return None
        codes: list[str] = []  # in the order written, each book once
        for arg in args:
            code = material_service.normalize_book_code(arg)
            if code is None:
                self._refuse(event, replies.invalid_book_code())
                return None
            if code not in codes:
                codes.append(code)
        if len(codes) > MAX_BOOK_CODES_PER_REQUEST:
            self._refuse(event, replies.too_many_books(MAX_BOOK_CODES_PER_REQUEST))
            return None
        category = material_service.COMMAND_CATEGORY[command.name]
        return self._fetch_materials(event, session, category, tuple(codes))

    def _fetch_materials(
        self,
        event: IncomingEvent,
        session: Session,
        category: str,
        book_codes: str | tuple[str, ...],
    ) -> Deferred:
        """Look in Google Drive for this category + book code(s) and send what is found.
        Any group where AK is ON may ask: there is no per-group file list."""
        codes = (book_codes,) if isinstance(book_codes, str) else tuple(book_codes)
        if self._drive is None:
            self._refuse(event, replies.drive_not_connected())
            return None
        if not self._files_user.allow(f"{event.chat_id}:{self._actor(event)}"):
            self._refuse(event, replies.SLOW_DOWN)
            return None
        _OUTCOME.set("later")  # the slow part reacts once it knows what the library has
        return lambda: self._send_from_drive(event, category, codes)

    def _send_from_drive(
        self, event: IncomingEvent, category: str, codes: tuple[str, ...]
    ) -> None:
        key = (event.chat_id, self._actor(event))
        if not self._claim_sending(key):  # this person's earlier files are still going out
            self._react(event, REACT_REFUSED)
            self._say(event, replies.batch_busy(), notice=True)
            return
        try:
            self._share_from_drive(event, category, codes)
        finally:
            self._release_sending(key)

    def _share_from_drive(
        self, event: IncomingEvent, category: str, codes: tuple[str, ...]
    ) -> None:
        label = CATEGORY_LABELS[category]
        try:
            # Drive is asked once for the category (the listing is remembered); each book
            # is then picked out of it, in the order it was asked for.
            results = [(code, self._drive.find(category, code)) for code in codes]
        except DriveError as err:
            logger.warning("drive: lookup failed: %s", err)
            self._react(event, REACT_REFUSED)
            self._say(event, replies.drive_unavailable(), notice=True)
            return
        files, owners, missing = collect_files(results)
        if not files:
            self._react(event, REACT_REFUSED)
            if len(codes) == 1:
                self._say(event, replies.materials_missing(label, codes[0]), notice=True)
            else:  # say so for every book instead of staying silent
                overview = replies.materials_overview(label, [(c, []) for c in codes])
                self._send_essential(event, overview)
            return
        self._react(event, REACT_OK)
        multi = len(codes) > 1
        if multi:  # the files of each book, separated and in the order asked
            rows = [(code, [f.name for f in found]) for code, found in results]
            self._send_essential(event, replies.materials_overview(label, rows))
        batch = FileBatch(
            event.chat_id,
            self._actor(event),
            ", ".join(code for code in codes if code not in missing),
            list(files),
            label=label,
            owners=owners,
            missing=missing,
            multi=multi,
        )
        self._forget_batch(batch.chat_id, batch.actor)  # a new request replaces the old list
        batch.busy = True
        self._send_batch(event, batch)

    def _claim_sending(self, key: tuple[str, str]) -> bool:
        """One person gets one list of files at a time: no second request, and no !more,
        may run while their files are going out."""
        with self._batch_lock:
            waiting = self._batches.get(key)
            if key in self._sending or (waiting is not None and waiting.busy):
                return False
            self._sending.add(key)
            return True

    def _release_sending(self, key: tuple[str, str]) -> None:
        with self._batch_lock:
            self._sending.discard(key)

    # -- sending files five at a time, with the More / Stop buttons -------------------
    def _send_batch(self, event: IncomingEvent, batch: FileBatch) -> None:
        """Send the next (up to) five files of this list. If more are waiting, say so and
        show the More / Stop buttons. `batch.busy` is set by the caller."""
        try:
            chunk = batch.files[batch.sent : batch.sent + MAX_FILES_PER_REQUEST]
            waiting = len(batch.files) - batch.sent
            self._say(
                event,
                replies.materials_sending(len(chunk), waiting, batch.book_code),
                notice=True,
            )
            for offset, file in enumerate(chunk):
                owner = batch.owners[batch.sent + offset]  # the book this file is listed under
                try:
                    stored_name = self._drive.local_copy(file)
                except DriveError as err:
                    logger.warning("drive: could not fetch a file: %s", err)
                    self._say(event, replies.library_failed(), notice=True)
                    self._forget_batch(batch.chat_id, batch.actor)
                    return
                extension = file_extension(file.name)  # .pdf, .docx, .txt, .cpp, ...
                title = (
                    file.name[: -len(extension)]
                    if file.name.lower().endswith(extension)
                    else file.name
                )
                info = MaterialInfo(0, title, owner, 0, stored_name, owner, batch.label)
                if not self._send_file(
                    event, info, extension, owner if batch.multi else None
                ):
                    # stop at the first failure instead of repeating the error
                    self._forget_batch(batch.chat_id, batch.actor)
                    return
            batch.sent += len(chunk)
            left = len(batch.files) - batch.sent
            if left <= 0:
                self._forget_batch(batch.chat_id, batch.actor)
                self._announce_done(event, batch)
                return
            batch.expires_at = self._clock() + BATCH_TTL_SECONDS
            self._remember_batch(batch)
            self._offer_more(event, batch, len(chunk), left)
        finally:
            batch.busy = False

    def _announce_done(self, event: IncomingEvent, batch: FileBatch) -> None:
        """Every file of the list has been shared: say so, tagging the person who asked."""
        who = event.raw_participant or event.sender_id
        text = replies.materials_done(
            jid_user(who) if who else None,
            batch.book_code,
            batch.label,
            len(batch.files),
            batch.missing,
        )
        self._send_essential(event, text, [who] if who else None)

    def _send_essential(
        self, event: IncomingEvent, text: str, mentions: list[str] | None = None
    ) -> None:
        """A message people must not miss (what to tap, that everything is shared). It is
        not behind the chat's reply limit: the per-person file limit already bounds it."""
        try:
            self._adapter.send_text(event.chat_id, text, mentions)
        except AdapterError as err:
            logger.warning("group: could not send the reply: %s", err)

    def _offer_more(
        self, event: IncomingEvent, batch: FileBatch, sent_now: int, left: int
    ) -> None:
        """"✅ MGT201 · 5 files · 8 left" with a More and a Stop button. If the adapter
        cannot show buttons, the same text goes out plainly: it also says what to type."""
        text = replies.materials_progress(batch.book_code, sent_now, left)
        # Not behind the chat's reply limit: without this message nobody knows how to
        # get the rest. It is already bounded by the per-person file limit.
        buttons = [
            Button("!more", replies.more_button(min(left, MAX_FILES_PER_REQUEST))),
            Button("!stop", replies.STOP_BUTTON),
        ]
        try:
            self._adapter.send_buttons(event.chat_id, text, buttons, self._name)
            return
        except AdapterError as err:
            logger.warning("group: buttons not available, sending plain text: %s", err)
        try:
            self._adapter.send_text(event.chat_id, text)
        except AdapterError as err:
            logger.warning("group: could not send the reply: %s", err)

    def _remember_batch(self, batch: FileBatch) -> None:
        with self._batch_lock:
            now = self._clock()
            for key in [k for k, b in self._batches.items() if b.expires_at <= now]:
                del self._batches[key]
            while len(self._batches) >= MAX_OPEN_BATCHES:
                del self._batches[next(iter(self._batches))]  # the oldest
            self._batches[(batch.chat_id, batch.actor)] = batch

    def _forget_batch(self, chat_id: str, actor: str) -> FileBatch | None:
        with self._batch_lock:
            return self._batches.pop((chat_id, actor), None)

    def _live_batch(self, chat_id: str, actor: str) -> FileBatch | None:
        """This person's waiting file list, unless it has expired. Caller holds the lock."""
        batch = self._batches.get((chat_id, actor))
        if batch is not None and batch.expires_at <= self._clock():
            del self._batches[(chat_id, actor)]
            return None
        return batch

    def _has_batch(self, event: IncomingEvent) -> bool:
        with self._batch_lock:
            return self._live_batch(event.chat_id, self._actor(event)) is not None

    def _more(self, event: IncomingEvent, command: Command, session: Session) -> Deferred:
        """!more (or the More button): the next five files of this person's list."""
        with self._batch_lock:
            batch = self._live_batch(event.chat_id, self._actor(event))
            others = batch is None and any(
                chat == event.chat_id and b.expires_at > self._clock()
                for (chat, _), b in self._batches.items()
            )
            busy = batch is not None and (
                batch.busy or (event.chat_id, self._actor(event)) in self._sending
            )
            if batch is not None and not busy:
                batch.busy = True  # a double tap must not send the same files twice
        if batch is None:
            self._refuse(event, replies.batch_not_yours() if others else replies.batch_expired())
            return None
        if busy:
            self._refuse(event, replies.batch_busy())
            return None
        if not self._files_user.allow(f"{event.chat_id}:{self._actor(event)}"):
            batch.busy = False
            self._refuse(event, replies.SLOW_DOWN)
            return None
        return lambda: self._send_batch(event, batch)

    def _stop(self, event: IncomingEvent, command: Command, session: Session) -> None:
        """!stop (or the Stop button): forget the rest of this person's file list."""
        batch = self._forget_batch(event.chat_id, self._actor(event))
        if batch is None:
            self._refuse(event, replies.batch_expired())
            return
        left = len(batch.files) - batch.sent
        self._say(event, replies.materials_stopped(batch.sent, left), notice=True)

    def _send_file(
        self,
        event: IncomingEvent,
        material: MaterialInfo,
        extension: str = ".pdf",
        book_code: str | None = None,
    ) -> bool:
        path = Path(self._settings.uploads_dir).resolve() / material.stored_name
        if not path.is_file():
            logger.error("material %s is missing on disk", material.id)
            self._say(event, replies.library_failed(), notice=True)
            return False
        try:
            self._adapter.send_document(
                event.chat_id,
                str(path),
                safe_filename(material.title, extension),
                replies.library_sending(material.title, book_code),
            )
        except AdapterError as err:
            logger.warning("library: could not send file: %s", err)
            self._say(event, replies.library_failed(), notice=True)
            return False
        return True