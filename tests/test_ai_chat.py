"""AK AI Chat: separate from !ask, switched by the owner, answers only owner + admins."""

from sqlalchemy import select

from backend.agent import replies
from backend.agent.llm import LLMError
from backend.database import session_scope
from backend.models.group import AuditLog, GroupSetting
from tests.helpers import (
    ADMIN_LID,
    ADMIN_PN,
    BOT_PN,
    GROUP,
    STUDENT2_LID,
    STUDENT2_PN,
    Stack,
    group_info,
)

GROUP_B = "120363000000000002@g.us"


def ready(chat: bool = True) -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    if chat:
        stack.as_owner("!chat on")
    stack.adapter.sent.clear()
    return stack


def chat_flag(stack: Stack, group: str = GROUP) -> bool:
    with session_scope(stack.sessions) as session:
        return bool(session.get(GroupSetting, group).chat_enabled)


def admin2(stack: Stack, text: str, **overrides) -> None:
    """A second group admin."""
    stack.send(
        text,
        sender_id=STUDENT2_PN,
        sender_alt_id=STUDENT2_LID,
        raw_participant=STUDENT2_LID,
        **overrides,
    )


# ---- who may switch it ---------------------------------------------------
def test_owner_can_turn_ai_chat_on_and_off():
    stack = ready(chat=False)
    assert chat_flag(stack) is False  # off by default
    stack.as_owner("!chat on")
    assert stack.replies[-1] == replies.chat_on() and chat_flag(stack) is True
    stack.as_owner("!chat off")
    assert stack.replies[-1] == replies.chat_off() and chat_flag(stack) is False
    with session_scope(stack.sessions) as session:
        actions = list(session.scalars(select(AuditLog.action)))
    assert "chat_on" in actions and "chat_off" in actions


def test_the_compact_form_and_repeats_work():
    stack = ready(chat=False)
    stack.as_owner("!chaton")
    assert chat_flag(stack) is True
    stack.as_owner("!chat on")
    assert stack.replies[-1] == replies.chat_already(True)
    stack.as_owner("!chatoff")
    assert chat_flag(stack) is False
    stack.as_owner("!chat")
    stack.as_owner("!chat maybe")
    assert stack.replies[-2:] == [replies.chat_usage()] * 2


def test_normal_members_and_group_admins_cannot_switch_it():
    stack = ready(chat=False)
    stack.send("!chat on")  # a normal member
    stack.as_admin("!chat on")  # a WhatsApp group admin
    assert stack.replies == [replies.ONLY_OWNER, replies.ONLY_OWNER]
    assert chat_flag(stack) is False
    stack.as_owner("!chat on")
    stack.as_admin("!chat off")
    stack.send("!chat off")
    assert chat_flag(stack) is True


def test_ai_chat_needs_ak_to_be_on_in_the_group():
    stack = Stack()
    stack.as_owner("!chat on")  # AK is off here: stays silent
    assert stack.replies == [] and chat_flag(stack) is False


# ---- who gets answers ------------------------------------------------------
def test_the_owner_gets_answers_even_without_being_a_group_admin():
    stack = ready()
    stack.as_owner("Hi AK, how are you?")
    assert stack.replies == ["Hello! How can I help you today?"]
    assert len(stack.chat_llm.calls) == 1


def test_group_admins_get_answers():
    stack = ready()
    stack.as_admin("Can you explain recursion simply?")
    assert stack.replies == ["Hello! How can I help you today?"]


def test_normal_members_get_no_conversational_answer():
    stack = ready()
    stack.send("Hello everyone, what is recursion?")
    stack.send("kya haal hai?")
    assert stack.replies == [] and stack.chat_llm.calls == []


def test_a_member_who_tags_or_calls_ak_gets_no_reply_at_all():
    stack = ready()
    stack.send("AK, hello")
    stack.send("@AK hi", mentioned_ids=["777888999@lid"])
    stack.send("thanks", quoted_sender_id="777888999@lid")  # a reply to AK's message
    assert (
        stack.replies == [] and stack.chat_llm.calls == []
    )  # no greeting, no AI answer


def test_when_off_nobody_gets_conversational_answers_but_commands_work():
    stack = ready(chat=False)
    stack.as_owner("Hello there")
    stack.as_admin("Hello there")
    assert stack.replies == [] and stack.chat_llm.calls == []
    stack.send("!help")
    assert "AK" in stack.replies[-1]


def test_turning_it_off_stops_the_answers():
    stack = ready()
    stack.as_owner("first")
    stack.as_owner("!chat off")
    stack.adapter.sent.clear()
    stack.as_owner("second")
    assert stack.replies == [] and len(stack.chat_llm.calls) == 1


def test_each_group_has_its_own_setting():
    stack = ready(chat=False)
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.as_owner("!chat on")  # only GROUP
    stack.adapter.sent.clear()
    stack.as_admin("hello", chat_id=GROUP_B)
    assert stack.replies == []  # GROUP_B is still off
    stack.as_admin("hello")
    assert stack.replies == ["Hello! How can I help you today?"]
    assert chat_flag(stack, GROUP) is True and chat_flag(stack, GROUP_B) is False


# ---- it must not disturb anything else --------------------------------------------
def test_ask_still_works_and_does_not_use_the_chat_model():
    stack = ready()
    stack.as_owner("!ask on")
    stack.add_material(["Photosynthesis turns light into chemical energy in plants."])
    stack.llm.reply = "Plants turn light into energy [1]."
    stack.adapter.sent.clear()
    stack.as_admin("!ask What is photosynthesis?")
    assert "Plants turn light into energy" in stack.replies[-1]
    assert "Sources" in stack.replies[-1]
    assert stack.chat_llm.calls == [] and len(stack.llm.calls) == 1


def test_commands_are_never_treated_as_chat():
    stack = ready()
    stack.as_admin("!help")
    stack.as_admin("!status")
    stack.as_admin("!thisdoesnotexist")
    assert stack.chat_llm.calls == []
    assert "AI Chat: ✅ ON" in stack.replies[1]


def test_status_shows_the_chat_setting():
    stack = ready(chat=False)
    stack.send("!status")
    assert "AI Chat: ⏸️ OFF" in stack.replies[-1]


def test_the_bot_never_answers_its_own_messages():
    stack = ready()
    stack.send("hello", sender_id=BOT_PN, sender_alt_id=None, raw_participant=None)
    assert stack.replies == [] and stack.chat_llm.calls == []


def test_status_posts_and_media_do_not_start_a_chat():
    stack = ready()
    stack.as_admin("look at this", message_type="image")
    stack.as_admin("a status post", message_type="group_status")
    stack.as_admin(None)
    stack.as_admin("   ")
    assert stack.chat_llm.calls == []


def test_a_duplicate_message_gets_one_answer():
    stack = ready()
    event = stack.event(
        "hello AK",
        sender_id=ADMIN_PN,
        sender_alt_id=ADMIN_LID,
        raw_participant=ADMIN_LID,
    )
    stack.router.handle_event(event)
    stack.router.handle_event(event)  # WhatsApp delivered it again
    assert len(stack.replies) == 1 and len(stack.chat_llm.calls) == 1


# ---- personality and memory -----------------------------------------------------
def test_ak_introduces_itself_as_an_ai_in_its_instructions():
    stack = ready()
    stack.as_owner("Are you a human?")
    system = stack.chat_llm.calls[-1][0]
    assert system["role"] == "system"
    assert "not a human" in system["content"] and "AK AI Assistant" in system["content"]
    assert "Roman Urdu" in system["content"]
    assert stack.chat_llm.calls[-1][-1] == {
        "role": "user",
        "content": "Are you a human?",
    }


def test_it_remembers_the_conversation_per_person():
    stack = ready()
    stack.as_admin("My name is Sara")
    stack.as_admin("What is my name?")
    second = stack.chat_llm.calls[-1]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert second[1]["content"] == "My name is Sara"
    stack.as_owner("What is my name?")  # the owner has a separate conversation
    assert [m["role"] for m in stack.chat_llm.calls[-1]] == ["system", "user"]


def test_history_is_limited_and_expires():
    from backend.agent.chat import ChatHistory

    now = [0.0]
    history = ChatHistory(4, 100, clock=lambda: now[0])
    for number in range(5):
        history.add_exchange("k", f"q{number}", f"a{number}")
    kept = history.get("k")
    assert len(kept) == 4 and kept[0]["content"] == "q3"
    now[0] = 101
    assert history.get("k") == []


# ---- failures and limits -----------------------------------------------------------
def test_a_model_failure_gives_a_polite_message_and_is_not_remembered():
    stack = ready()
    stack.chat_llm.error = LLMError("down")
    stack.as_owner("hello")
    assert stack.replies == [replies.trouble()]
    stack.chat_llm.error = None
    stack.as_owner("hello again")
    assert len(stack.chat_llm.calls[-1]) == 2  # system + the new message only


def test_one_person_is_rate_limited():
    stack = ready()
    for number in range(8):
        stack.as_owner(f"message {number}")
    assert len(stack.chat_llm.calls) == 6
    assert stack.replies[-1] == replies.SLOW_DOWN


def test_very_long_messages_are_refused_politely():
    stack = ready()
    stack.as_owner("x" * 1500)
    assert stack.chat_llm.calls == []
    assert stack.replies == [replies.chat_too_long(1000)]