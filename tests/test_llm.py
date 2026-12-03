import httpx
import pytest

from backend.agent.llm import GroqGateway, LLMError

MESSAGES = [{"role": "user", "content": "hi"}]
OK_BODY = {
    "choices": [{"message": {"content": "  Hello there  "}}],
    "usage": {"prompt_tokens": 11, "completion_tokens": 3},
}


class FakeResponses:
    """Replaces httpx.post: hands out the prepared answers one by one and remembers each request."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append(
            {"url": url, "json": json, "headers": headers, "timeout": timeout}
        )
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, body, extra_headers = answer
        return httpx.Response(status, json=body, headers=extra_headers or {})


def gateway(
    monkeypatch, *answers, key="gsk_secretvalue", model="openai/gpt-oss-20b", retries=2
):
    fake = FakeResponses(*answers)
    monkeypatch.setattr(httpx, "post", fake)
    sleeps = []
    gate = GroqGateway(
        key,
        model,
        "https://api.groq.com/openai/v1/",
        timeout=7,
        max_retries=retries,
        sleep=sleeps.append,
    )
    return gate, fake, sleeps


def test_a_good_answer_is_returned_trimmed_with_token_counts(monkeypatch):
    gate, fake, _ = gateway(monkeypatch, (200, OK_BODY, None))
    result = gate.complete(MESSAGES, max_tokens=500)
    assert (result.text, result.prompt_tokens, result.completion_tokens) == (
        "Hello there",
        11,
        3,
    )
    call = fake.calls[0]
    assert call["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert call["headers"] == {"Authorization": "Bearer gsk_secretvalue"}
    assert call["timeout"] == 7
    assert call["json"]["model"] == "openai/gpt-oss-20b"
    assert call["json"]["max_completion_tokens"] == 500
    assert call["json"]["reasoning_effort"] == "low"


def test_other_models_do_not_get_the_reasoning_setting(monkeypatch):
    gate, fake, _ = gateway(monkeypatch, (200, OK_BODY, None), model="some/other-model")
    gate.complete(MESSAGES)
    assert "reasoning_effort" not in fake.calls[0]["json"]


def test_without_a_key_nothing_is_sent(monkeypatch):
    gate, fake, _ = gateway(monkeypatch, key="")
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        gate.complete(MESSAGES)
    assert fake.calls == []


def test_a_busy_server_is_retried_politely_then_succeeds(monkeypatch):
    gate, fake, sleeps = gateway(
        monkeypatch,
        (429, {}, {"retry-after": "2"}),
        (503, {}, None),
        (200, OK_BODY, None),
    )
    assert gate.complete(MESSAGES).text == "Hello there"
    assert len(fake.calls) == 3
    assert sleeps == [2.0, 1.0]  # waited as told, then backed off


def test_a_very_long_retry_after_is_capped(monkeypatch):
    gate, _, sleeps = gateway(
        monkeypatch, (429, {}, {"retry-after": "120"}), (200, OK_BODY, None)
    )
    gate.complete(MESSAGES)
    assert sleeps == [5.0]


def test_it_gives_up_after_the_last_try_without_sleeping_again(monkeypatch):
    gate, fake, sleeps = gateway(
        monkeypatch, (500, {}, None), (500, {}, None), (500, {}, None)
    )
    with pytest.raises(LLMError, match="3 tries"):
        gate.complete(MESSAGES)
    assert len(fake.calls) == 3 and len(sleeps) == 2


def test_network_problems_and_timeouts_are_retried(monkeypatch):
    gate, fake, _ = gateway(
        monkeypatch,
        httpx.ConnectTimeout("slow"),
        httpx.ConnectError("down"),
        (200, OK_BODY, None),
    )
    assert gate.complete(MESSAGES).text == "Hello there"
    assert len(fake.calls) == 3


def test_a_rejected_request_is_not_retried_and_the_key_is_never_shown(monkeypatch):
    body = {"error": {"message": "Invalid API key"}}
    gate, fake, sleeps = gateway(monkeypatch, (401, body, None))
    with pytest.raises(LLMError) as caught:
        gate.complete(MESSAGES)
    assert "401" in str(caught.value) and "Invalid API key" in str(caught.value)
    assert "gsk_secretvalue" not in str(caught.value)
    assert len(fake.calls) == 1 and sleeps == []


def test_empty_or_oddly_shaped_answers_are_errors(monkeypatch):
    empty = {"choices": [{"message": {"content": None}}]}
    for bad in (empty, {"unexpected": True}, {"choices": []}):
        gate, _, _ = gateway(monkeypatch, (200, bad, None))
        with pytest.raises(LLMError):
            gate.complete(MESSAGES)