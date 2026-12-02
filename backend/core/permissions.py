import logging
import time
from collections.abc import Callable, Iterable

from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import jid_user

logger = logging.getLogger(__name__)


def is_owner(owner_number: str, sender_ids: Iterable[str | None]) -> bool:
    """True if one of the sender's IDs is the Master Owner's phone number."""
    owner = "".join(ch for ch in owner_number if ch.isdigit())
    return bool(owner) and owner in {jid_user(i) for i in sender_ids}


class AdminChecker:
    """Answers 'is this person a WhatsApp admin of this group?' using the
    group's member list from the adapter. Results are cached briefly so a
    busy group does not make AK ask WhatsApp on every message."""

    def __init__(
        self,
        adapter: WhatsAppAdapter,
        ttl_seconds: float = 30,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._adapter = adapter
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, dict]] = {}

    def _info(self, chat_id: str) -> dict | None:
        cached = self._cache.get(chat_id)
        if cached and self._clock() - cached[0] < self._ttl:
            return cached[1]
        try:
            info = self._adapter.group_info(chat_id)
        except AdapterError as err:
            logger.warning("could not read the group's member list: %s", err)
            return None
        self._cache[chat_id] = (self._clock(), info)
        return info

    @staticmethod
    def _person_users(person: dict) -> set[str]:
        return {jid_user(person.get(key)) for key in ("id", "lid", "phone_number")} - {
            ""
        }

    def is_admin(self, chat_id: str, sender_ids: Iterable[str | None]) -> bool:
        """Deny by default: if the member list is unavailable the answer is False."""
        info = self._info(chat_id)
        if not info:
            return False
        wanted = {jid_user(i) for i in sender_ids} - {""}
        return any(
            person.get("admin") and wanted & self._person_users(person)
            for person in info.get("participants", [])
        )

    def bot_is_admin(self, chat_id: str) -> bool:
        info = self._info(chat_id)
        return bool(info and info.get("bot_is_admin"))

    def find_member(self, chat_id: str, ids: Iterable[str | None]) -> dict | None:
        """The group's own record of a person (it has the ID in the form WhatsApp
        uses inside this group), found from any of their IDs."""
        wanted = {jid_user(i) for i in ids} - {""}
        info = self._info(chat_id)
        for person in (info or {}).get("participants", []):
            if wanted & self._person_users(person):
                return person
        return None

    @staticmethod
    def person_users(person: dict) -> set[str]:
        return AdminChecker._person_users(person)

    def member_key(self, chat_id: str, ids: Iterable[str | None]) -> str:
        """One stable key per person, even though WhatsApp may show the same
        person as a phone number in one place and as a LID in another."""
        wanted = {jid_user(i) for i in ids} - {""}
        info = self._info(chat_id)
        for person in (info or {}).get("participants", []):
            if wanted & self._person_users(person):
                return jid_user(person.get("phone_number")) or jid_user(
                    person.get("id")
                )
        return min(wanted) if wanted else "unknown"
