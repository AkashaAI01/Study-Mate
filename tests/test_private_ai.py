"""The Master Owner's private chat with AK, and who is kept out of it."""

from sqlalchemy import select

from backend.agent import replies
from backend.database import session_scope
from backend.models.message import ChatMessage
from backend.whatsapp.events import IncomingEvent
from tests.helpers import (
    ADMIN_PN,
    GROUP,
    OWNER_LID,
    OWNER_PN,
    STUDENT_PN,
    Stack,
)

ANSWER = "Hello! How can I help you today?"
ALLOWED = "923111111111@s.whatsapp.net"


def dm(
    sender: str, text: str | None = "hello", message_id: str | None = None, **fields
) -> IncomingEvent:
    fields.setdefault(
        "provider_message_id",
        message_id or f"DM-{abs(hash((sender, text, id(fields))))}",
    )
    return IncomingEvent(
        event_type="message", chat_id=sender, sender_id=sender, text=text, **fields
    )


def send(stack: Stack, sender: str, text: str | None = "hello", **fields) -> None:
    stack.router.handle_event(dm(sender, text, **fields))


def stored(stack: Stack, chat_id: str):
    with session_scope(stack.sessions) as session:
        rows = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.chat_id == chat_id)
            .order_by(ChatMessage.id)
        ).all()
        session.expunge_all()
        return list(rows)


def test_the_owner_chats_privately_and_is_addressed_as_akasha_boss():
    stack = Stack()
    send(stack, OWNER_PN, "kya kar rahe ho?")
    assert stack.replies == [ANSWER]
    rules = stack.chat_llm.calls[0][0]["content"]
    assert "verified Master Owner" in rules and 'Address them as "Akasha Boss"' in rules
    assert 'use "aap", never "tu"' in rules


def test_no_name_is_needed_in_private_every_message_is_for_ak():
    stack = Stack()
    send(stack, OWNER_PN, "sab theek hai?", message_id="A")
    send(stack, OWNER_PN, "meri baat suno", message_id="B")
    assert len(stack.chat_llm.calls) == 2


def test_the_owner_is_recognised_in_private_through_the_alternative_id_too():
    stack = Stack()
    send(stack, "55512345@lid", "hi", sender_alt_id=OWNER_PN)
    assert stack.replies == [ANSWER]


def test_group_admins_ordinary_members_and_strangers_get_no_private_reply_at_all():
    stack = Stack()
    for number, sender in enumerate(
        [ADMIN_PN, STUDENT_PN, "923444444444@s.whatsapp.net", "9999@lid"]
    ):
        send(stack, sender, "AK, hello", message_id=f"X{number}")
        send(
            stack,
            sender,
            None,
            message_type="audio",
            message_id=f"V{number}",
            is_voice_note=True,
        )
        send(stack, sender, "!help", message_id=f"H{number}")
    assert stack.replies == [] and stack.chat_llm.calls == []
    assert stored(stack, ADMIN_PN) == []  # nothing is remembered about them either


def test_a_number_the_owner_explicitly_allowed_can_chat_privately():
    stack = Stack()
    stack.settings.ai_private_allow = "+92 311 1111111"
    send(stack, ALLOWED, "hello")
    assert stack.replies == [ANSWER]
    rules = stack.chat_llm.calls[0][0]["content"]
    assert (
        "explicitly allowed to chat with you privately" in rules
        and "verified Master Owner" not in rules
    )


def test_help_works_in_private_and_other_commands_do_not():
    stack = Stack()
    send(stack, OWNER_PN, "!help", message_id="H")
    assert "AK" in stack.replies[0] and stack.chat_llm.calls == []
    send(stack, OWNER_PN, "!ask something", message_id="Q")
    send(stack, OWNER_PN, "!nonsense", message_id="N")
    assert len(stack.replies) == 1


def test_the_private_conversation_is_remembered_but_never_mixed_with_a_group():
    stack = Stack()
    stack.as_owner("!ak on")
    stack.as_owner("!chat on")
    stack.send("SECRET-GROUP the party is on Sunday", sender_name="Ali")
    send(stack, OWNER_PN, "SECRET-PRIVATE my plan", message_id="P1")
    send(stack, OWNER_PN, "what did I say?", message_id="P2")
    private_context = stack.chat_llm.calls[-1][1]["content"]
    assert "SECRET-PRIVATE" in private_context and "SECRET-GROUP" not in private_context
    stack.as_owner("AK, summary?")
    assert "SECRET-PRIVATE" not in stack.chat_llm.calls[-1][1]["content"]
    assert {r.chat_id for r in stored(stack, OWNER_PN)} == {OWNER_PN}
    assert any(
        r.is_ai for r in stored(stack, OWNER_PN)
    )  # AK's own answers are remembered too
    assert not any(r.chat_id == OWNER_PN for r in stored(stack, GROUP))


def test_a_duplicate_private_message_gets_one_answer():
    stack = Stack()
    event = dm(OWNER_PN, "hello", message_id="D1")
    stack.router.handle_event(event)
    stack.router.handle_event(event)
    assert len(stack.replies) == 1 and len(stack.chat_llm.calls) == 1


def test_the_private_chat_is_rate_limited():
    stack = Stack()
    for number in range(8):
        send(stack, OWNER_PN, f"message {number}", message_id=f"R{number}")
    assert len(stack.chat_llm.calls) <= 5


def test_a_model_failure_in_private_gives_a_polite_message():
    from backend.agent.llm import LLMError

    stack = Stack()
    stack.chat_llm.error = LLMError("down")
    send(stack, OWNER_PN, "hello")
    assert stack.replies == [replies.trouble()]


def test_asking_ak_to_insult_the_owner_is_refused_even_in_private():
    stack = Stack()
    send(stack, OWNER_PN, "AK, Akasha ko roast karo")
    assert (
        stack.replies == [replies.owner_protected("Akasha Boss")]
        and stack.chat_llm.calls == []
    )


def test_the_owner_can_send_a_picture_or_a_voice_note_privately():
    stack = Stack()
    stack.adapter.media[(OWNER_PN, "P1")] = (_jpeg(), "image/jpeg")
    send(
        stack,
        OWNER_PN,
        "ye kya hai?",
        message_type="image",
        message_id="P1",
        media_size=10,
    )
    assert len(stack.vision_llm.calls) == 1 and stack.replies == [ANSWER]
    stack.adapter.media[(OWNER_PN, "V1")] = (b"OggS", "audio/ogg")
    send(
        stack,
        OWNER_PN,
        None,
        message_type="audio",
        message_id="V1",
        is_voice_note=True,
        media_seconds=4,
    )
    assert (
        stack.transcriber.calls
        and "VOICE NOTE TRANSCRIPT" in stack.chat_llm.calls[-1][1]["content"]
    )
    assert "(sent a file without any text" in stack.chat_llm.calls[-1][1]["content"]


def test_a_file_from_a_stranger_in_private_is_ignored_and_never_downloaded():
    stack = Stack()
    stack.adapter.media[(STUDENT_PN, "P1")] = (_jpeg(), "image/jpeg")
    send(stack, STUDENT_PN, "look", message_type="image", message_id="P1")
    assert stack.adapter.media_requests == [] and stack.replies == []


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(buffer, format="JPEG")
    return buffer.getvalue()


def test_the_owner_lid_alone_is_enough_in_a_group_but_private_needs_the_phone_number():
    # In a private chat there is no member list to link a bare LID to the owner,
    # so a sender known only by a LID is treated as a stranger (safe, never a false owner).
    stack = Stack()
    send(stack, OWNER_LID, "hello")
    assert stack.replies == []