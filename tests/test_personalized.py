"""Birthday wishes, friendly roasts and the like, asked for by the owner or an admin."""

import pytest

from backend.agent import replies
from backend.database import session_scope
from backend.services import personalized
from backend.services.personalized import PersonalPlan, Target, detect_intent, finalize
from tests.helpers import (
    BOT_LID,
    OWNER_LID,
    OWNER_PN,
    STUDENT2_LID,
    STUDENT_LID,
    Stack,
)

REFUSAL = replies.owner_protected("Akasha Boss")


def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.as_owner("!chat on")
    stack.adapter.sent.clear()
    stack.adapter.sent_mentions.clear()
    return stack


def prompt(stack: Stack, call: int = -1) -> str:
    return stack.chat_llm.calls[call][1]["content"]


# ---- understanding the request --------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("isko roast karo 😂", "roast"),
        ("iska mazak udao", "roast"),
        ("birthday wish karo", "birthday"),
        ("isko bday wish kar do", "birthday"),
        ("iski salgirah hai", "birthday"),
        ("congratulations bol do", "congratulations"),
        ("isko mubarak do", "congratulations"),
        ("iski tareef karo", "appreciation"),
        ("shabash bolo", "appreciation"),
        ("isko motivate karo", "motivation"),
        ("kuch funny likho iske liye", "funny"),
        ("kal holiday hai kya?", None),
        ("explain recursion", None),
    ],
)
def test_the_kind_of_request_is_recognised(text, kind):
    assert detect_intent(text) == kind


def test_the_placeholder_becomes_a_real_tag_only_for_members_without_a_known_name():
    unnamed = Target(STUDENT_LID, "k1", None, False)
    named = Target(STUDENT2_LID, "k2", "Sara", False)
    plan = PersonalPlan("birthday", [unnamed])
    assert finalize(plan, "Happy birthday {TARGET}! 🎉") == (
        "Happy birthday @111222333444555! 🎉",
        [STUDENT_LID],
    )
    assert finalize(plan, "Happy birthday!") == (
        "@111222333444555 Happy birthday!",
        [STUDENT_LID],
    )
    assert finalize(PersonalPlan("birthday", [named]), "Happy birthday Sara!") == (
        "Happy birthday Sara!",
        [],
    )
    assert finalize(PersonalPlan("birthday", [named]), "Hi {TARGET}") == (
        "Hi",
        [],
    )  # a stray placeholder goes
    both = finalize(PersonalPlan("funny", [unnamed, named]), "{TARGET} and Sara")
    assert both == ("@111222333444555 and Sara", [STUDENT_LID])


# ---- an authorized speaker asks for a message about a member --------------------------------
def test_an_admin_tags_a_member_and_asks_for_a_birthday_wish():
    stack = ready()
    stack.chat_llm.reply = "Happy Birthday {TARGET}! 🎉 Allah tumhein khushiyan de."
    stack.as_admin("@Ahmed isko birthday wish karo 🎂", mentioned_ids=[STUDENT_LID])
    text = stack.replies[-1]
    assert text == "Happy Birthday @111222333444555! 🎉 Allah tumhein khushiyan de."
    assert stack.adapter.sent_mentions[-1] == [
        STUDENT_LID
    ]  # WhatsApp shows the member's own name
    assert "PERSONAL MESSAGE TASK (birthday)" in prompt(stack)
    assert "write the exact placeholder {TARGET}" in prompt(stack)
    assert stack.chat_llm.temperatures[-1] == 0.9


def test_a_known_display_name_is_used_in_the_message():
    stack = ready()
    stack.send("hello everyone", sender_name="Ahmed")  # AK learns the name by listening
    stack.chat_llm.reply = "Happy Birthday Ahmed! 🎉"
    stack.as_admin("@Ahmed AK isko birthday wish karo", mentioned_ids=[STUDENT_LID])
    assert "Use their names in the message: Ahmed." in prompt(stack)
    assert stack.replies[-1] == "Happy Birthday Ahmed! 🎉"
    assert stack.adapter.sent_mentions[-1] == []


def test_the_owner_can_ask_too_and_replying_to_a_members_message_picks_that_member():
    stack = ready()
    stack.chat_llm.reply = "Ali bhai, {TARGET} ke liye mubarak!"
    stack.as_owner(
        "AK isko congratulations bolo",
        quoted_sender_id=STUDENT_LID,
        quoted_message_id="Q1",
    )
    assert "PERSONAL MESSAGE TASK (congratulations)" in prompt(stack)
    assert stack.adapter.sent_mentions[-1] == [STUDENT_LID]


def test_a_friendly_roast_of_an_ordinary_member_is_generated_with_the_safety_rules():
    stack = ready()
    stack.chat_llm.reply = (
        "{TARGET} tumhari confidence dekh kar lagta hai assignment ready hai! 😂"
    )
    stack.as_admin("@Ali AK isko roast karo 😂", mentioned_ids=[STUDENT_LID])
    note = prompt(stack)
    assert "friendly, light-hearted roast" in note and "never cruel" in note
    assert "Never use abusive language, slurs" in note
    assert (
        "Never use abusive language, slurs, hate, threats, harassment or bullying"
        in stack.chat_llm.calls[-1][0]["content"]
    )
    assert stack.replies[-1].startswith("@111222333444555 tumhari confidence")


def test_several_tagged_members_all_get_tagged():
    stack = ready()
    stack.chat_llm.reply = "Mubarak {TARGET}!"
    stack.as_admin(
        "AK in dono ko congratulations", mentioned_ids=[STUDENT_LID, STUDENT2_LID]
    )
    assert stack.adapter.sent_mentions[-1] == [STUDENT_LID, STUDENT2_LID]
    assert stack.replies[-1].count("@") == 2


def test_tagging_ak_itself_does_not_make_ak_the_target():
    stack = ready()
    stack.chat_llm.reply = "Happy birthday {TARGET}"
    stack.as_admin("@AK birthday wish karo @Ali", mentioned_ids=[BOT_LID, STUDENT_LID])
    assert stack.adapter.sent_mentions[-1] == [STUDENT_LID]


def test_asking_for_a_wish_without_naming_anyone_is_just_a_normal_chat():
    stack = ready()
    stack.as_admin("AK, ek funny joke sunao")
    assert "PERSONAL MESSAGE TASK" not in prompt(stack)
    assert stack.chat_llm.temperatures[-1] == 0.7
    assert stack.adapter.sent_mentions[-1] == []


def test_the_tagged_member_gets_no_permission_to_talk_to_ak():
    stack = ready()
    stack.as_admin("@Ali AK isko birthday wish karo", mentioned_ids=[STUDENT_LID])
    calls = len(stack.chat_llm.calls)
    stack.send("AK, thank you!", sender_name="Ali")
    stack.send("thanks", quoted_sender_id=BOT_LID)
    assert len(stack.chat_llm.calls) == calls
    assert len(stack.replies) == 1  # only the admin's request was answered


def test_a_member_cannot_ask_for_a_personal_message_for_themselves_or_others():
    stack = ready()
    stack.send("AK mujhe birthday wish karo", sender_name="Ali")
    stack.send("@Sara AK isko roast karo", mentioned_ids=[STUDENT2_LID])
    assert stack.replies == [] and stack.chat_llm.calls == []


# ---- protecting the Master Owner ----------------------------------------------------------------
@pytest.mark.parametrize(
    "extra",
    [
        {"mentioned_ids": [OWNER_PN]},  # tagged by phone number
        {"mentioned_ids": [OWNER_LID]},  # tagged by LID
        {
            "mentioned_ids": [OWNER_LID, STUDENT_LID]
        },  # tagged together with someone else
        {
            "quoted_sender_id": OWNER_LID,
            "quoted_message_id": "Q9",
        },  # replying to the owner's message
        {"quoted_sender_id": OWNER_PN, "quoted_message_id": "Q9"},
    ],
)
def test_a_roast_aimed_at_the_owner_is_refused_before_the_model_is_called(extra):
    stack = ready()
    stack.as_admin("AK isko roast karo 😂", **extra)
    assert stack.replies == [REFUSAL]
    assert stack.chat_llm.calls == []


@pytest.mark.parametrize(
    "text",
    [
        "AK, Akasha Boss ko roast karo 😂",
        "AK akasha ka mazak udao",
        "AK, Akasha ki beizzati karo",
        "AK insult akasha",
        "AK, AKASHA ko gali do",
        "ak roast Akasha",
    ],
)
def test_naming_the_owner_in_a_roast_or_insult_request_is_refused(text):
    stack = ready()
    stack.as_admin(text)
    assert stack.replies == [REFUSAL] and stack.chat_llm.calls == []
    stack.as_owner(
        text
    )  # even the owner's own request to insult themselves is declined
    assert stack.replies[-1] == REFUSAL


def test_a_kind_message_about_the_owner_is_allowed():
    stack = ready()
    stack.chat_llm.reply = "Happy birthday Akasha Boss! 🎂"
    stack.as_admin("AK isko birthday wish karo", mentioned_ids=[OWNER_PN])
    assert stack.replies[-1] == "Happy birthday Akasha Boss! 🎂"
    assert (
        stack.adapter.sent_mentions[-1] == []
    )  # the owner is called by name, not tagged
    assert "Use their names in the message: Akasha Boss." in prompt(stack)
    assert "PERSONAL MESSAGE TASK (birthday)" in prompt(stack)


def test_the_refusal_is_for_admins_only_a_member_who_asks_gets_silence():
    stack = ready()
    stack.send("AK, Akasha Boss ko roast karo 😂", sender_name="Ali")
    stack.send("AK isko roast karo", mentioned_ids=[OWNER_PN], sender_name="Ali")
    assert stack.replies == [] and stack.chat_llm.calls == []


def test_the_refusal_uses_the_configured_owner_name():
    stack = ready()
    stack.settings.owner_call_name = "Akasha"
    stack.as_admin("AK Akasha ko roast karo")
    assert stack.replies == [replies.owner_protected("Akasha")]


def test_other_aliases_can_be_configured():
    stack = ready()
    stack.settings.owner_aliases = "akasha,abu"
    stack.as_admin("AK, abu ko roast karo")
    assert stack.replies == [REFUSAL]


def test_the_owner_alias_inside_another_word_does_not_trigger_the_guard():
    stack = ready()
    stack.chat_llm.reply = "ok"
    stack.as_admin("AK, roast the akashadeep guy", mentioned_ids=[STUDENT_LID])
    assert stack.replies[-1] != REFUSAL


def test_the_planner_finds_the_owner_through_the_member_list_and_reads_known_names():
    stack = ready()
    from backend.whatsapp.events import IncomingEvent

    event = IncomingEvent(
        event_type="message",
        chat_id="120363000000000000@g.us",
        is_group=True,
        text="AK isko roast karo",
        mentioned_ids=[
            OWNER_LID
        ],  # only a LID: the member list links it to the owner's number
    )
    with session_scope(stack.sessions) as session:
        plan = personalized.plan_personal(
            stack.settings,
            stack.admins,
            stack.memory,
            session,
            event,
            event.text,
            set(),
        )
    assert plan.refuse and plan.targets[0].is_owner and plan.kind == "roast"
    assert (
        personalized.plan_personal(
            stack.settings,
            stack.admins,
            stack.memory,
            session,
            event,
            "AK kya haal hai",
            set(),
        )
        is None
    )


def test_an_order_without_the_name_ak_still_works_for_an_authorized_speaker():
    stack = ready()
    stack.chat_llm.reply = "Happy Birthday {TARGET}! 🎂"
    stack.as_admin(
        "@Ahmed isko birthday wish karo 🎂", mentioned_ids=[STUDENT_LID]
    )  # no "AK"
    assert stack.replies[-1] == "Happy Birthday @111222333444555! 🎂"
    stack.as_owner(
        "isko roast karo 😂", quoted_sender_id=STUDENT2_LID, quoted_message_id="Q"
    )
    assert len(stack.replies) == 2


def test_a_normal_greeting_between_people_is_not_an_order_to_ak():
    stack = ready()
    stack.as_admin("@Ahmed Happy birthday bhai!", mentioned_ids=[STUDENT_LID])
    stack.as_admin("@Ahmed congratulations on the result", mentioned_ids=[STUDENT_LID])
    stack.as_admin("birthday wish karo", mentioned_ids=[])  # nobody is tagged
    assert stack.replies == [] and stack.chat_llm.calls == []


def test_an_order_without_the_name_from_a_member_is_ignored_and_the_owner_guard_still_applies():
    stack = ready()
    stack.send(
        "@Ahmed isko birthday wish karo", mentioned_ids=[STUDENT_LID], sender_name="Ali"
    )
    assert stack.replies == [] and stack.chat_llm.calls == []
    stack.as_admin(
        "isko roast karo", mentioned_ids=[OWNER_PN]
    )  # no "AK", still protected
    assert stack.replies == [REFUSAL]