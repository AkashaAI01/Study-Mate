from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.config import settings
from backend.core.rate_limit import SlidingWindowLimiter
from backend.main import app
from backend.whatsapp.events import IncomingEvent
from tests.helpers import GROUP, OWNER_PN, STUDENT_PN, Stack


def personal(sender: str, text: str) -> IncomingEvent:
    return IncomingEvent(
        event_type="message", chat_id=sender, sender_id=sender, text=text
    )


def test_personal_chat_only_answers_the_owner():
    stack = Stack()
    stack.router.handle_event(personal(STUDENT_PN, "!help"))
    assert stack.replies == []
    stack.router.handle_event(personal(OWNER_PN, "!help"))
    assert len(stack.replies) == 1 and "created by Abu Akasha" in stack.replies[0]


def test_owner_chats_with_the_ai_in_private():
    stack = Stack()
    stack.router.handle_event(personal(OWNER_PN, "hello"))
    assert stack.replies == ["Hello! How can I help you today?"]


def test_without_an_ai_the_owner_still_gets_the_old_greeting():
    stack = Stack()
    stack.router._assistant = None
    stack.router.handle_event(personal(OWNER_PN, "hello"))
    assert "*!help*" in stack.replies[0]


def test_non_message_and_empty_events_are_ignored():
    stack = Stack()
    stack.router.handle_event(
        IncomingEvent(event_type="member_joined", chat_id=GROUP, is_group=True)
    )
    stack.router.handle_event(personal(OWNER_PN, "   "))
    assert stack.replies == []


def test_the_router_survives_an_unexpected_error(monkeypatch):
    stack = Stack()

    def boom(event):
        raise RuntimeError("boom")

    monkeypatch.setattr(stack.router._groups, "handle", boom)
    stack.send("!help")  # must not raise


def test_limiter_forgets_old_events():
    now = [0.0]
    limiter = SlidingWindowLimiter(2, window_seconds=10, clock=lambda: now[0])
    assert limiter.allow("a") and limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")
    now[0] = 11.0
    assert limiter.allow("a")


def test_webhook_answers_fast_and_works_in_the_background(monkeypatch, isolated_router):
    monkeypatch.setattr(settings, "adapter_shared_secret", SecretStr("test-secret"))
    client = TestClient(app)
    base = {
        "event_type": "message",
        "chat_id": GROUP,
        "is_group": True,
        "sender_id": OWNER_PN,
    }
    headers = {"X-Adapter-Secret": "test-secret"}
    response = client.post(
        "/webhook/adapter/event", json={**base, "text": "!ak on"}, headers=headers
    )
    assert response.status_code == 200
    assert response.json() == {"status": "received"}
    assert "now ON" in isolated_router.replies[0]