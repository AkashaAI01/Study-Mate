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

STICKER_WARNING_LIMIT = 3
ON_WORDS = {"on", "start"}
OFF_WORDS = {"off", "stop"}
ONLY_ADMINS = "Only group admins can use this command."


@dataclass(frozen=True)
class Command:
    name: str
    args: tuple[str, ...] = ()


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
    if not name:  # a lone "!" or "! ak on"
        if len(words) > 1:
            name, words = words[1].lower(), words[1:]
        else:
            return None
    # Compact forms: !stickeron, !stickeroff, !akon, !botoff
    match = re.fullmatch(r"(sticker|ak|bot)(on|off|start|stop)", name)
    if match:
        return Command(_canonical(match.group(1), agent_name), (match.group(2),))
    return Command(_canonical(name, agent_name), tuple(w.lower() for w in words[1:]))


def _canonical(name: str, agent_name: str) -> str:
    return "ak" if name in {"bot", agent_name.lower()} else name


class GroupHandler:
    """Everything AK does inside a WhatsApp group.

    Safe by default: a group is ignored until one of its admins (or the Master
    Owner) turns AK on, and every switch starts OFF.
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
        stickers can never swallow the alert that tells admins about it."""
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

    @staticmethod
    def _sender_ids(event: IncomingEvent) -> list[str | None]:
        return [event.sender_id, event.sender_alt_id, event.raw_participant]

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
                self._enforce_stickers(event, session)
                return
            if command is None:
                self._maybe_greet(event, text)
                return
            handler = {
                "help": self._help,
                "status": self._status,
                "sticker": self._sticker_switch,
                "resetwarn": self._resetwarn,
            }.get(command.name)
            if handler:
                handler(event, command, session)

    # -- commands ------------------------------------------------------
    def _power(self, event: IncomingEvent, command: Command, session: Session) -> None:
        action = command.args[0] if command.args else ""
        if action not in ON_WORDS | OFF_WORDS:
            return
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        turning_on = action in ON_WORDS
        actor = jid_user(event.sender_id or event.raw_participant)
        if setting.bot_enabled == turning_on:
            self._say(
                event,
                f"{self._name} is already {'ON' if turning_on else 'OFF'} in this group.",
            )
            return
        setting.bot_enabled = turning_on
        group_service.log_audit(
            session, event.chat_id, actor, f"bot_{'on' if turning_on else 'off'}"
        )
        if turning_on:
            self._say(
                event,
                f"{self._name} is now ON in this group. Type !help to see what I can do.",
            )
        else:
            self._say(
                event,
                f"{self._name} is now OFF in this group. An admin can turn me on again with !{self._name.lower()} on.",
            )

    def _help(self, event: IncomingEvent, command: Command, session: Session) -> None:
        self._say(event, help_text(self._name))

    def _status(self, event: IncomingEvent, command: Command, session: Session) -> None:
        setting = group_service.get_setting(session, event.chat_id)
        sticker = (
            "ON (stickers and GIFs are deleted)"
            if setting.sticker_protection
            else "OFF (stickers allowed)"
        )
        admin = (
            "yes"
            if self._admins.bot_is_admin(event.chat_id)
            else "no (I need admin rights to delete messages)"
        )
        self._say(
            event,
            f"{self._name} is ON.\nSticker protection: {sticker}\nI am a group admin: {admin}",
        )

    def _sticker_switch(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        action = command.args[0] if command.args else ""
        if action not in {"on", "off"}:
            self._say(event, "Use !sticker on or !sticker off.")
            return
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        setting = group_service.get_setting(session, event.chat_id)
        setting.sticker_protection = action == "on"
        group_service.log_audit(
            session,
            event.chat_id,
            jid_user(event.sender_id or event.raw_participant),
            f"sticker_{action}",
        )
        if action == "off":
            self._say(
                event,
                "Sticker protection is now OFF. Everyone can send stickers and GIFs.",
            )
            return
        reply = "Sticker protection is now ON. Stickers and GIFs from members will be deleted and the sender warned."
        if not self._admins.bot_is_admin(event.chat_id):
            reply += "\nI am not a group admin yet, so I cannot delete anything. Please make me an admin."
        self._say(event, reply)

    def _resetwarn(
        self, event: IncomingEvent, command: Command, session: Session
    ) -> None:
        if not self._may_manage(event):
            self._say(event, ONLY_ADMINS)
            return
        target = (
            event.mentioned_ids[0] if event.mentioned_ids else event.quoted_sender_id
        )
        if not target:
            self._say(
                event,
                "Mention the member or reply to their message, for example: @member !resetwarn",
            )
            return
        key = self._admins.member_key(event.chat_id, [target])
        group_service.reset_warnings(session, event.chat_id, key)
        group_service.log_audit(
            session,
            event.chat_id,
            jid_user(event.sender_id or event.raw_participant),
            "resetwarn",
            key,
        )
        self._say(event, f"Warnings cleared for @{jid_user(target)}.", [target])

    def _maybe_greet(self, event: IncomingEvent, text: str) -> None:
        bots = {jid_user(i) for i in self._safe_bot_ids()}
        mentioned = bots & {jid_user(i) for i in event.mentioned_ids}
        replied = jid_user(event.quoted_sender_id) in bots - {""}
        if mentioned or replied or self._name_called(text):
            self._say(event, greeting_text(self._name))

    def _safe_bot_ids(self) -> list[str]:
        try:
            return self._adapter.bot_ids()
        except AdapterError as err:
            logger.warning("could not read the bot's own IDs: %s", err)
            return []

    # -- sticker protection --------------------------------------------
    def _enforce_stickers(self, event: IncomingEvent, session: Session) -> None:
        setting = group_service.get_setting(session, event.chat_id)
        if not setting.sticker_protection:
            return  # OFF: stickers are allowed, nothing is deleted
        if self._may_manage(event):
            return  # admins and the owner may send stickers
        if not self._admins.bot_is_admin(event.chat_id):
            logger.warning(
                "sticker rule: bot is not admin in chat=%s, cannot delete",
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
            logger.warning("sticker rule: could not delete: %s", err)
            group_service.log_audit(
                session, event.chat_id, "AK", "delete_sticker", member, outcome="failed"
            )
            return

        count = group_service.add_warning(session, event.chat_id, member, "sticker")
        group_service.log_audit(session, event.chat_id, "AK", "delete_sticker", member)
        who = event.raw_participant or event.sender_id
        if not who:
            return
        self._say(
            event,
            f"@{jid_user(who)} Stickers and GIFs are not allowed in this group. Warning {count}/{STICKER_WARNING_LIMIT}.",
            [who],
            notice=True,
        )
        if count == STICKER_WARNING_LIMIT:
            self._say(
                event,
                f"@{jid_user(who)} has reached {STICKER_WARNING_LIMIT} sticker warnings. Admins, you can decide what to do next.",
                [who],
                notice=True,
            )
