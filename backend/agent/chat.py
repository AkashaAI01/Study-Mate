import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

from backend.agent.llm import LLM, LLMError
from backend.agent.prompts import chat_messages

MAX_REPLY_CHARS = 1500


@dataclass(frozen=True)
class ChatResult:
    status: str  # replied | error
    text: str = ""


class ChatHistory:
    """The last few messages of each conversation, kept in memory only.

    A conversation is identified by a key (group + person), so one admin's chat
    never leaks into another admin's. Old conversations expire.
    """

    def __init__(
        self,
        max_messages: int,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_conversations: int = 500,
    ):
        self._max_messages = max(2, max_messages)
        self._ttl = ttl_seconds
        self._clock = clock
        self._max_conversations = max_conversations
        self._items: OrderedDict[str, tuple[float, deque]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> list[dict]:
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return []
            if self._clock() - entry[0] > self._ttl:
                del self._items[key]
                return []
            return list(entry[1])

    def add_exchange(self, key: str, user_text: str, reply: str) -> None:
        with self._lock:
            entry = self._items.pop(key, None)
            messages = (
                entry[1]
                if entry and self._clock() - entry[0] <= self._ttl
                else deque(maxlen=self._max_messages)
            )
            messages.append({"role": "user", "content": user_text})
            messages.append({"role": "assistant", "content": reply})
            self._items[key] = (self._clock(), messages)
            while len(self._items) > self._max_conversations:
                self._items.popitem(last=False)


class ChatService:
    """AK's open conversation. Unlike QAService it does NOT read the study notes."""

    def __init__(
        self,
        llm: LLM,
        agent_name: str,
        history: ChatHistory,
        max_tokens: int = 600,
    ):
        self._llm = llm
        self._name = agent_name
        self._history = history
        self._max_tokens = max_tokens

    def reply(self, key: str, text: str) -> ChatResult:
        """Answer one chat message. `key` ties the message to its conversation."""
        try:
            result = self._llm.complete(
                chat_messages(self._name, self._history.get(key), text),
                self._max_tokens,
            )
        except LLMError:
            return ChatResult("error")
        answer = result.text.strip()
        if not answer:
            return ChatResult("error")
        answer = answer[:MAX_REPLY_CHARS]
        self._history.add_exchange(key, text, answer)
        return ChatResult("replied", answer)