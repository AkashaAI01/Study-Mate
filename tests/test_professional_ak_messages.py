from backend.agent import replies
from tests.helpers import GROUP, Stack


def test_ak_identity_and_generic_library_caption():
    intro = replies.intro("AK")
    assert "AK — AI Assistant" in intro
    assert "Ak Owner — Akasha" in intro
    assert "Study Mate Assistant" not in intro

    caption = replies.library_sending("Confidential-Original-File-Name.pdf")
    assert caption == (
        "📚 *Fetched from AK's Library*\\n"
        "🎓 Your study material is ready!\\n"
        "— Akasha"
    )
    assert "Confidential-Original-File-Name" not in caption


def test_message_signature_is_added_only_once():
    message = replies.with_signature("Hello from AK")
    assert message.endswith("— Akasha")
    assert replies.with_signature(message) == message


def test_repeated_feature_switches_report_existing_state():
    stack = Stack()
    stack.as_owner("!ak on")

    stack.as_owner("!ask on")
    stack.as_owner("!ask on")
    assert "Academic Q&A is already ON" in stack.replies[-1]

    stack.as_owner("!chat on")
    stack.as_owner("!chat on")
    assert "AI Chat is already ON" in stack.replies[-1]

    stack.as_admin("!sticker on")
    stack.as_admin("!sticker on")
    assert "already ON" in stack.replies[-1]

    stack.as_admin("!grouptimer on")
    stack.as_admin("!grouptimer on")
    assert "the group timer is already on" in stack.replies[-1].lower()


def test_open_close_commands_do_not_repeat_a_state_change():
    stack = Stack()
    stack.as_owner("!ak on")

    stack.as_admin("!open")
    assert "already open" in stack.replies[-1]

    stack.as_admin("!close")
    stack.as_admin("!close")
    assert stack.adapter.closed_calls == [(GROUP, True)]
    assert "already closed" in stack.replies[-1]

    stack.as_admin("!open")
    assert stack.adapter.closed_calls == [(GROUP, True), (GROUP, False)]
