import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from backend.agent import replies
from backend.agent.academic_qa import QAService
from backend.agent.prompts import MAX_QUESTION_CHARS
from backend.config import Settings
from backend.core.logging import mask_id
from backend.core.permissions import AdminChecker, is_owner
from backend.core.rate_limit import SlidingWindowLimiter
from backend.database import session_scope
from backend.services import group_service, material_service
from backend.services.material_service import MaterialInfo
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent, jid_user

logger = logging.getLogger(__name__)

WARNING_LIMIT = 3
ON_WORDS = {"on", "start"}
OFF_WORDS = {"off", "stop"}
MAX_LIST_ITEMS = 30

ASK_PER_USER_PER_MINUTE = 3
ASK_PER_GROUP_PER_MINUTE = 10
FILES_PER_USER_PER_MINUTE = 3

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
    match = re.fullmatch(r"(sticker|groupstatus|ak|bot|ask)(on|off|start|stop)", name)
    if match:
        return Command(_canonical(match.group(1), agent_name), (match.group(2),))
    return Command(_canonical(name, agent_name), tuple(w.lower() for w in words[1:]))


def rest_of_command(text: str) -> str:
    """Everything after the command word, exactly as typed ('!ask What is RAG?' -> 'What is RAG?')."""
    match = re.match(r"^\s*!\s*\S+\s*(.*)$", text, flags=re.DOTALL)
    return match.group(1).strip() if match else ""


def safe_filename(title: str) -> str:
    cleaned = re.sub(r"[^\w .-]", "", title, flags=re.UNICODE)
    cleaned = re.sub(r"\.{2,}", ".", cleaned).strip(" .")[:80] or "file"
    return f"{cleaned}.pdf"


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
    ):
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

    def _name_called(self, text: str) -> bool:
        return (
            re.match(rf"^{re.escape(self._name)}\s*[,:]", text, flags=re.IGNORECASE)
            is not None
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

        deferred: Deferred = None
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, event.chat_id)

            if command and command.name == "ak":
                self._power(event, command, session)
            elif not setting.bot_enabled:
                pass  # deny by default: stay silent in groups where AK is off
            elif event.message_type in {"sticker", "gif"}:
                self._enforce(event, session, "sticker")
            elif event.message_type == "group_status":
                self._enforce(event, session, "groupstatus")
            elif command is None:
                self._maybe_greet(event, text)
            else:
                handler = {
                    "help": self._help,
                    "status": self._status,
                    "sticker": self._rule_switch,
                    "groupstatus": self._rule_switch,
                    "resetwarn": self._resetwarn,
                    "kick": self._kick,
                    "add": self._add,
                    "open": self._open_close,
                    "close": self._open_close,
                    "ask": self._ask,
                    "notes": self._library,
                    "assignment": self._library,
                    "papers": self._library,
                }.get(command.name)
                if handler:
                    deferred = handler(event, command, session)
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
            self._say(event, replies.ONLY_OWNER)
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
            self._say(event, replies.ONLY_OWNER)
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
            ),
        )

    def _maybe_greet(self, event: IncomingEvent, text: str) -> None:
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        mentioned = bots & {jid_user(i) for i in event.mentioned_ids}
        replied = jid_user(event.quoted_sender_id) in bots - {""}
        if mentioned or replied or self._name_called(text):
            self._say(event, replies.greeting(self._name))

    # -- rule switches (stickers, group status) -------------------------
    def _rule_switch(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        column, noun, label = RULES[command.name]
        action = command.args[0] if command.args else ""
        if action not in {"on", "off"}:
            self._say(event, replies.rule_usage(command.name))
            return
        if not self._may_manage(event):
            self._say(event, replies.ONLY_ADMINS)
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
        self._say(
            event,
            replies.warning(jid_user(who), noun, count, WARNING_LIMIT),
            [who],
            notice=True,
        )
        if count == WARNING_LIMIT:
            self._say(
                event,
                replies.warning_limit(jid_user(who), WARNING_LIMIT),
                [who],
                notice=True,
            )

    def _resetwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._say(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._ack(event, replies.need_target("resetwarn"))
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
            self._say(event, replies.ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._ack(event, replies.need_target("kick"))
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, replies.NEED_ADMIN)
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
            self._say(event, replies.ONLY_ADMINS)
            return
        digits = "".join(ch for ch in " ".join(command.args) if ch.isdigit())
        if not 8 <= len(digits) <= 15 or digits.startswith("0"):
            self._ack(event, replies.add_usage())
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, replies.NEED_ADMIN)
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
            self._say(event, replies.ONLY_ADMINS)
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, replies.NEED_ADMIN)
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
            self._say(event, replies.ask_off())
            return None
        if not rest:
            self._say(event, replies.ask_usage())
            return None
        if len(rest) > MAX_QUESTION_CHARS:
            self._say(event, replies.ask_too_long(MAX_QUESTION_CHARS))
            return None
        user = f"{event.chat_id}:{self._actor(event)}"
        if not (self._ask_user.allow(user) and self._ask_group.allow(event.chat_id)):
            self._say(event, replies.SLOW_DOWN)
            return None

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

    # -- notes, assignments, past papers ----------------------------------------
    def _library(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> Deferred:
        kind = command.name
        items = material_service.list_materials(
            session, event.chat_id, material_service.TYPE_BY_COMMAND[kind]
        )
        if not items:
            self._say(event, replies.library_empty(kind))
            return None
        rest = rest_of_command(event.text or "")
        if not rest:
            shown = items[:MAX_LIST_ITEMS]
            rows = [(i.title, i.subject, i.pages) for i in shown]
            self._say(
                event, replies.library_list(kind, rows, hidden=len(items) - len(shown))
            )
            return None

        matches = material_service.pick(items, rest)
        if not matches:
            self._say(event, replies.library_no_match(kind))
            return None
        if len(matches) > 1:
            rows = [(i.title, i.subject, i.pages) for i in matches[:MAX_LIST_ITEMS]]
            self._say(
                event,
                replies.library_list(kind, rows)
                + "\n\n💡 Be more specific to get one file.",
            )
            return None
        if not self._files_user.allow(f"{event.chat_id}:{self._actor(event)}"):
            self._say(event, replies.SLOW_DOWN)
            return None
        chosen = matches[0]
        return lambda: self._send_file(event, chosen)

    def _send_file(self, event: IncomingEvent, material: MaterialInfo) -> None:
        path = Path(self._settings.uploads_dir).resolve() / material.stored_name
        if not path.is_file():
            logger.error("material %s is missing on disk", material.id)
            self._say(event, replies.library_failed(), notice=True)
            return
        try:
            self._adapter.send_document(
                event.chat_id,
                str(path),
                safe_filename(material.title),
                replies.library_sending(material.title),
            )
        except AdapterError as err:
            logger.warning("library: could not send file: %s", err)
            self._say(event, replies.library_failed(), notice=True)