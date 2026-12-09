from dataclasses import dataclass

from backend.agent.llm import LLM, LLMError
from backend.agent.prompts import chat_messages

MAX_REPLY_CHARS = 1500


@dataclass(frozen=True)
class ChatResult:
    status: str  # replied | error
    text: str = ""


class ChatService:
    """AK's open conversation. Unlike QAService it does NOT read the study notes.

    It only turns what the backend has already decided (who is speaking, the recent
    chat, any image or voice description) into a reply. It never decides permissions."""

    def __init__(
        self,
        llm: LLM,
        agent_name: str,
        max_tokens: int = 600,
        owner_call_name: str = "Akasha Boss",
    ):
        self._llm = llm
        self._name = agent_name
        self._max_tokens = max_tokens
        self._owner_call_name = owner_call_name

    def converse(
        self,
        *,
        role: str,  # "owner" | "admin" | "member" (an explicitly allowed private chat)
        who: str | None,
        context_lines: list[str],
        text: str,
        extras: list[str] | None = None,
        task_note: str = "",
        temperature: float | None = 0.7,
    ) -> ChatResult:
        messages = chat_messages(
            self._name,
            role=role,
            call_name=self._owner_call_name,
            who=who,
            context_lines=context_lines,
            text=text,
            extras=extras,
            task_note=task_note,
        )
        try:
            result = self._llm.complete(messages, self._max_tokens, temperature)
        except LLMError:
            return ChatResult("error")
        answer = result.text.strip()
        if not answer:
            return ChatResult("error")
        return ChatResult("replied", answer[:MAX_REPLY_CHARS])