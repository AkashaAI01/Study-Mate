"""Small in-memory helpers that need no database.

* PendingSelections remembers "this person was shown the !notes menu for CS101",
  so that their reply "2" can be understood. Each entry expires, so an old menu
  can never trigger a later request by accident.
* RecentMessageIds remembers the IDs of messages we already handled, so a message
  that WhatsApp delivers twice is answered only once.

Both forget everything when the server restarts. That is fine here: a menu
lasts two minutes, and a duplicate arrives within seconds.
"""

import threading
import time
from collections import OrderedDict
from collections.abc import Callable

MENU_TTL_SECONDS = 120


class PendingSelections:
    def __init__(
        self,
        ttl_seconds: float = MENU_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        max_items: int = 1000,
    ):
        self._ttl = ttl_seconds
        self._clock = clock
        self._max = max_items
        self._items: OrderedDict[tuple[str, str], tuple[str, float]] = OrderedDict()
        self._lock = threading.Lock()

    def set(self, group_id: str, user_id: str, book_code: str) -> None:
        """Remember the menu shown to this user in this group (replaces any older one)."""
        with self._lock:
            self._items.pop((group_id, user_id), None)
            self._items[(group_id, user_id)] = (book_code, self._clock() + self._ttl)
            while len(self._items) > self._max:
                self._items.popitem(last=False)

    def take(self, group_id: str, user_id: str) -> str | None:
        """Return the book code and forget the menu. None if there is none or it expired."""
        with self._lock:
            entry = self._items.pop((group_id, user_id), None)
        if entry is None:
            return None
        book_code, expires = entry
        return book_code if self._clock() < expires else None

    def has(self, group_id: str, user_id: str) -> bool:
        """True if an unexpired menu is waiting (does not consume it)."""
        with self._lock:
            entry = self._items.get((group_id, user_id))
            if entry is None:
                return False
            if self._clock() >= entry[1]:
                del self._items[(group_id, user_id)]
                return False
            return True


class RecentMessageIds:
    def __init__(
        self,
        ttl_seconds: float = 600,
        clock: Callable[[], float] = time.monotonic,
        max_items: int = 5000,
    ):
        self._ttl = ttl_seconds
        self._clock = clock
        self._max = max_items
        self._seen: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()

    def already_seen(self, message_id: str | None) -> bool:
        """True if this message ID was handled recently; otherwise remember it.
        Messages without an ID are never treated as duplicates."""
        if not message_id:
            return False
        now = self._clock()
        with self._lock:
            while self._seen:
                oldest_id, stamp = next(iter(self._seen.items()))
                if now - stamp <= self._ttl and len(self._seen) <= self._max:
                    break
                del self._seen[oldest_id]
            if message_id in self._seen:
                return True
            self._seen[message_id] = now
            return False