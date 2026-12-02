import logging
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from backend.agent.prompts import greeting_text, help_text
from backend.config import Settings
from backend.core.logging import mask_id
from backend.core.permissions import AdminChecker, is_owner
from backend.core.rate_limit import SlidingWindowLimiter
from backend.database import session_scope
from backend.services import group_service
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent, jid_user

logger = logging.getLogger(__name__)

WARNING_LIMIT = 3
ON_WORDS = {"on", "start"}
OFF_WORDS = {"off", "stop"}
ONLY_ADMINS = "Only group admins can use this command."
NEED_ADMIN = "I need to be a group admin to do that. Please make me an admin."

# Which setting column each rule uses, and how its warning is worded.
RULES = {
    "sticker": ("sticker_protection", "Stickers and GIFs", "Sticker protection"),
    "groupstatus": (
        "group_status_protection",
        "Group status posts",
        "Group status protection",
    ),
}


@dataclass(frozen=True)
class Command:
    name: str
    args: tuple[str, ...] = ()


def _canonical(name: str, agent_name: str) -> str:
    return "ak" if name in {"bot", agent_name.lower()} else name


def parse_command(text: str, agent_name: str) -> Command | None:
    """Understand commands such as '!help', '!ak on', '!stickeroff' and 'AK start'.

    Admin actions start with '!'. The plain-words forms 'AK on', 'AK start',
    'AK off' and 'AK stop' also work, so an admin can just say them.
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
    # Compact forms: !stickeron, !stickeroff, !groupstatuson, !akon, !botoff
    match = re.fullmatch(r"(sticker|groupstatus|ak|bot)(on|off|start|stop)", name)
    if match:
        return Command(_canonical(match.group(1), agent_name), (match.group(2),))
    return Command(_canonical(name, agent_name), tuple(w.lower() for w in words[1:]))


class GroupHandler:
    """Everything AK does inside a WhatsApp group.

    Safe by default: a group is ignored until one of its admins (or the Master
    Owner) turns AK on, every switch starts OFF, and only group admins or the
    owner can give commands that change anything.
    """

    def __init__(
        self,
        adapter: WhatsAppAdapter,
        settings: Settings,
        limiter: SlidingWindowLimiter,
        notice_limiter: SlidingWindowLimiter,
        session_factory: sessionmaker,
        admins: AdminChecker,
    ):
        self._adapter = adapter
        self._settings = settings
        self._limiter = limiter  # for replies to commands and chat
        self._notice_limiter = notice_limiter  # for rule-enforcement warnings
        self._sessions = session_factory
        self._admins = admins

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
        Enforcement warnings have their own, larger allowance, so a burst of
        violations can never swallow the alert that tells admins about it."""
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
        """Answer a command that an admin (or the owner) was allowed to give. Admins use
        the larger allowance, so a busy admin is never left without an answer."""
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

    def _may_manage(self, event: IncomingEvent) -> bool:
        ids = self._sender_ids(event)
        return is_owner(self._settings.owner_number, ids) or self._admins.is_admin(
            event.chat_id, ids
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
        with session_scope(self._sessions) as session:
            setting = group_service.get_setting(session, event.chat_id)

            if command and command.name == "ak":
                self._power(event, command, session)
                return
            if not setting.bot_enabled:
                return  # deny by default: stay silent in groups where AK is off
            if event.message_type in {"sticker", "gif"}:
                self._enforce(event, session, "sticker")
                return
            if event.message_type == "group_status":
                self._enforce(event, session, "groupstatus")
                return
            if command is None:
                self._maybe_greet(event, text)
                return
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
            }.get(command.name)
            if handler:
                handler(event, command, session)

    # -- on / off --------------------------------------------------------
    def _power(self, event: IncomingEvent, command: Command, session: Session) -> None:
        action = command.args[0] if command.args else ""
        if action not in ON_WORDS | OFF_WORDS:
            return
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        turning_on = action in ON_WORDS
        if setting.bot_enabled == turning_on:
            self._ack(
                event,
                f"{self._name} is already {'ON' if turning_on else 'OFF'} in this group.",
            )
            return
        setting.bot_enabled = turning_on
        group_service.log_audit(
            session,
            event.chat_id,
            self._actor(event),
            f"bot_{'on' if turning_on else 'off'}",
        )
        if turning_on:
            self._ack(
                event,
                f"{self._name} is now ON in this group. Type !help to see what I can do.",
            )
        else:
            self._ack(
                event,
                f"{self._name} is now OFF in this group. An admin can turn me on again with !{self._name.lower()} on.",
            )

    # -- information -------------------------------------------------------
    def _help(self, event: IncomingEvent, command: Command, session: Session) -> None:
        self._say(event, help_text(self._name))

    def _status(self, event: IncomingEvent, command: Command, session: Session) -> None:
        setting = group_service.get_setting(session, event.chat_id)
        sticker = (
            "ON (deleted and warned)" if setting.sticker_protection else "OFF (allowed)"
        )
        status = (
            "ON (deleted and warned)"
            if setting.group_status_protection
            else "OFF (allowed)"
        )
        admin = (
            "yes"
            if self._admins.bot_is_admin(event.chat_id)
            else "no (I need admin rights to delete or remove)"
        )
        self._say(
            event,
            f"{self._name} is ON.\nStickers and GIFs: {sticker}\nGroup status posts: {status}\nI am a group admin: {admin}",
        )

    def _maybe_greet(self, event: IncomingEvent, text: str) -> None:
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        mentioned = bots & {jid_user(i) for i in event.mentioned_ids}
        replied = jid_user(event.quoted_sender_id) in bots - {""}
        if mentioned or replied or self._name_called(text):
            self._say(event, greeting_text(self._name))

    # -- rule switches (stickers, group status) -------------------------
    def _rule_switch(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        column, noun, label = RULES[command.name]
        action = command.args[0] if command.args else ""
        if action not in {"on", "off"}:
            self._say(event, f"Use !{command.name} on or !{command.name} off.")
            return
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        setattr(setting, column, action == "on")
        group_service.log_audit(
            session, event.chat_id, self._actor(event), f"{command.name}_{action}"
        )
        if action == "off":
            self._ack(event, f"{label} is now OFF. {noun} are allowed.")
            return
        reply = f"{label} is now ON. {noun} from members will be deleted and the sender warned."
        if not self._admins.bot_is_admin(event.chat_id):
            reply += "\nI am not a group admin yet, so I cannot delete anything. Please make me an admin."
        self._ack(event, reply)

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
            f"@{jid_user(who)} {noun} are not allowed in this group. Warning {count}/{WARNING_LIMIT}.",
            [who],
            notice=True,
        )
        if count == WARNING_LIMIT:
            self._say(
                event,
                f"@{jid_user(who)} has reached {WARNING_LIMIT} warnings. Admins, you can decide what to do next.",
                [who],
                notice=True,
            )

    def _resetwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._ack(
                event,
                "Mention the member or reply to their message, for example: @member !resetwarn",
            )
            return
        key = self._admins.member_key(event.chat_id, [target])
        group_service.reset_warnings(session, event.chat_id, key)
        group_service.log_audit(
            session, event.chat_id, self._actor(event), "resetwarn", key
        )
        self._ack(event, f"Warnings cleared for @{jid_user(target)}.", [target])

    # -- members ---------------------------------------------------------------
    def _kick(self, event: IncomingEvent, command: Command, session: Session) -> None:
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        target = self._target_id(event)
        if not target:
            self._ack(
                event, "Mention the member or reply to their message, then write !kick."
            )
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, NEED_ADMIN)
            return
        person = self._admins.find_member(event.chat_id, [target])
        if person is None:
            self._ack(event, "I cannot find that member in this group.")
            return

        their_ids = self._admins.person_users(person)
        if their_ids & {jid_user(i) for i in self._safe_bot_ids()}:
            self._ack(event, "I cannot remove myself.")
            return
        if is_owner(self._settings.owner_number, list(their_ids)):
            self._ack(event, "I will not remove my owner.")
            return
        if person.get("admin"):
            self._ack(
                event,
                "I cannot remove another group admin. Remove their admin role first.",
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
                "I could not remove them. Please try again, or remove them by hand.",
            )
            return

        status = str(results[0].get("status", "?")) if results else "?"
        if status.startswith("2"):
            group_service.reset_warnings(session, event.chat_id, key)
            group_service.log_audit(
                session, event.chat_id, self._actor(event), "kick", key
            )
            self._ack(event, f"Removed @{jid_user(target)} from the group.", [target])
        else:
            group_service.log_audit(
                session,
                event.chat_id,
                self._actor(event),
                "kick",
                key,
                outcome=f"refused {status}",
            )
            self._ack(event, f"WhatsApp did not remove them (code {status}).")

    def _add(self, event: IncomingEvent, command: Command, session: Session) -> None:
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        digits = "".join(ch for ch in " ".join(command.args) if ch.isdigit())
        if not 8 <= len(digits) <= 15 or digits.startswith("0"):
            self._ack(
                event,
                "Write the number with the country code, for example: !add 923001234567",
            )
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, NEED_ADMIN)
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
                event, "I could not add them. Please try again, or add them by hand."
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
            self._ack(event, "Added the new member to the group.")
        elif status == "409":
            self._ack(event, "That person is already in this group.")
        else:
            self._ack(
                event,
                f"WhatsApp did not add them directly (code {status}). They may need to be invited "
                "with the group link, or their privacy settings do not allow being added.",
            )

    def _open_close(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        if not self._admins.bot_is_admin(event.chat_id):
            self._ack(event, NEED_ADMIN)
            return
        closing = command.name == "close"
        try:
            self._adapter.set_group_closed(event.chat_id, closing)
        except AdapterError as err:
            logger.warning("open/close: failed: %s", err)
            self._ack(event, "I could not change the group setting. Please try again.")
            return
        group_service.log_audit(
            session, event.chat_id, self._actor(event), command.name
        )
        if closing:
            self._ack(event, "The group is now closed. Only admins can send messages.")
        else:
            self._ack(event, "The group is now open. Everyone can send messages.")
