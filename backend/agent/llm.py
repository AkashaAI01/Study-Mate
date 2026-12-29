import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 5.0


class LLMError(Exception):
    """The AI model could not give an answer. The message never contains the key."""


@dataclass(frozen=True)
class LLMResult:
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None  # "length" means the answer was cut off


class LLM(Protocol):
    def complete(
        self,
        messages: list[dict],
        max_tokens: int = 1200,
        temperature: float | None = None,
    ) -> LLMResult: ...


class GroqGateway:
    """The one place AK talks to the AI model: with a timeout, a few polite
    retries, and token counts in the log (never the questions or answers)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float = 25,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        max_backoff: float = MAX_BACKOFF_SECONDS,
        reasoning_effort: str = "low",
    ):
        self._max_backoff = max_backoff
        self._reasoning_effort = reasoning_effort
        self._api_key = api_key
        self._model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep

    def complete(
        self,
        messages: list[dict],
        max_tokens: int = 1200,
        temperature: float | None = None,
    ) -> LLMResult:
        """`temperature` defaults to a careful 0.2 (study answers); chat and jokes ask for more."""
        if not self._api_key:
            raise LLMError("GROQ_API_KEY is not set")
        body: dict = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.2 if temperature is None else temperature,
            "max_completion_tokens": max_tokens,
        }
        if self._model.startswith("openai/gpt-oss"):
            # "low" = fewer hidden thinking tokens, faster and cheaper
            body["reasoning_effort"] = self._reasoning_effort
        headers = {"Authorization": f"Bearer {self._api_key}"}

        last_problem = "unknown problem"
        for attempt in range(self._max_retries + 1):
            started = time.monotonic()
            try:
                response = httpx.post(
                    self._url, json=body, headers=headers, timeout=self._timeout
                )
            except httpx.HTTPError as err:
                last_problem = f"network problem ({type(err).__name__})"
                self._wait(attempt)
                continue
            if response.status_code in RETRY_STATUS:
                last_problem = f"Groq answered {response.status_code}"
                self._wait(attempt, response.headers.get("retry-after"))
                continue
            if response.status_code != 200:
                raise LLMError(
                    f"Groq refused the request ({response.status_code}): {self._api_message(response)}"
                )
            return self._parse(response, time.monotonic() - started)
        raise LLMError(
            f"Groq did not answer after {self._max_retries + 1} tries: {last_problem}"
        )

    def _wait(self, attempt: int, retry_after: str | None = None) -> None:
        if attempt >= self._max_retries:
            return  # no sleeping after the last try
        try:
            delay = float(retry_after) if retry_after else 0.5 * 2**attempt
        except ValueError:
            delay = 0.5 * 2**attempt
        self._sleep(min(delay, self._max_backoff))

    @staticmethod
    def _api_message(response: httpx.Response) -> str:
        try:
            return str(response.json()["error"]["message"])[:200]
        except (ValueError, KeyError, TypeError):
            return "no details"

    def _parse(self, response: httpx.Response, seconds: float) -> LLMResult:
        try:
            data = response.json()
            choice = data["choices"][0]
            text = (choice["message"]["content"] or "").strip()
        except (ValueError, KeyError, IndexError, TypeError) as err:
            raise LLMError("Groq sent an answer in an unexpected shape") from err
        if not text:
            raise LLMError("Groq sent an empty answer")
        usage = data.get("usage") or {}
        logger.info(
            "llm: model=%s prompt_tokens=%s completion_tokens=%s seconds=%.1f",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            seconds,
        )
        return LLMResult(
            text,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            choice.get("finish_reason"),
        )