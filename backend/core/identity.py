"""Who is speaking? The ONE place that decides who AK may talk to.

Authority comes only from facts the backend can check:
  * the sender's WhatsApp IDs, which the adapter takes from WhatsApp's own message
    metadata (a display name, the message text, a quoted message or an @mention are
    never looked at), compared with the owner configured in .env; and
  * the group's member list from WhatsApp, which says who is an admin of THAT group.

Nothing a person types can change the answer. The AI model is never asked who is
the owner or an admin; it is told the result.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from backend.config import Settings
from backend.core.permissions import AdminChecker
from backend.whatsapp.events import IncomingEvent, jid_user


@dataclass(frozen=True)
class Speaker:
    is_master_owner: bool = False
    is_authorized_admin: bool = False  # a WhatsApp admin of THIS group
    explicitly_allowed: bool = (
        False  # a number named in AI_PRIVATE_ALLOW (private chat only)
    )

    @property
    def role(self) -> str:
        if self.is_master_owner:
            return "owner"
        if self.is_authorized_admin:
            return "admin"
        return "member"

    @property
    def can_receive_ai_reply(self) -> bool:
        """The one gate in front of every AI answer."""
        return (
            self.is_master_owner or self.is_authorized_admin or self.explicitly_allowed
        )


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def owner_users(settings: Settings) -> set[str]:
    """The owner's identities (digits only): OWNER_NUMBER, plus the optional extra
    MASTER_OWNER_ID (for example the owner's LID). Both come from .env only."""
    found = {_digits(settings.owner_number)}
    extra = settings.master_owner_id.strip()
    found.add(jid_user(extra) if "@" in extra else _digits(extra))
    return found - {""}


def owner_aliases(settings: Settings) -> list[str]:
    return [a.strip().lower() for a in settings.owner_aliases.split(",") if a.strip()]


def _sender_ids(event: IncomingEvent) -> list[str | None]:
    return [event.sender_id, event.sender_alt_id, event.raw_participant]


def is_owner_identity(
    settings: Settings,
    admins: AdminChecker | None,
    chat_id: str | None,
    ids: Iterable[str | None],
) -> bool:
    """True if these WhatsApp IDs belong to the Master Owner.

    First the direct match. If WhatsApp only gave a LID, the group's member list
    (from WhatsApp) links that LID to its phone number, so the owner is still found."""
    owners = owner_users(settings)
    ids = list(ids)
    if not owners:
        return False
    if owners & {jid_user(i) for i in ids}:
        return True
    if admins is not None and chat_id:
        person = admins.find_member(chat_id, ids)
        if person is not None and owners & admins.person_users(person):
            return True
    return False


def resolve_group_speaker(
    settings: Settings, admins: AdminChecker, event: IncomingEvent
) -> Speaker:
    ids = _sender_ids(event)
    return Speaker(
        is_master_owner=is_owner_identity(settings, admins, event.chat_id, ids),
        is_authorized_admin=admins.is_admin(event.chat_id, ids),
    )


def resolve_private_speaker(settings: Settings, event: IncomingEvent) -> Speaker:
    """Private chats: the Master Owner, or a number explicitly listed in AI_PRIVATE_ALLOW.
    Being a group admin gives NO private-chat access."""
    ids = _sender_ids(event)
    if is_owner_identity(settings, None, None, ids):
        return Speaker(is_master_owner=True)
    allowed = {_digits(n) for n in settings.ai_private_allow.split(",")} - {""}
    return Speaker(explicitly_allowed=bool(allowed & {jid_user(i) for i in ids}))