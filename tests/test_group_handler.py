from backend.services import group_service
from backend.whatsapp.group_handler import STICKER_WARNING_LIMIT, parse_command
from tests.helpers import (
    ADMIN_LID,
    GROUP,
    STUDENT2_LID,
    STUDENT2_PN,
    STUDENT_LID,
    STUDENT_PN,
    Stack,
)


def warnings_of(stack: Stack, user: str = "923001234567") -> int:
    from backend.database import session_scope

    with session_scope(stack.sessions) as session:
        return group_service.get_warnings(session, GROUP, user, "sticker")


def enable(stack: Stack, sticker: bool = False) -> None:
    stack.as_admin("!ak on")
    if sticker:
        stack.as_admin("!sticker on")
    stack.adapter.sent.clear()
    stack.adapter.sent_mentions.clear()


# ---- parsing ---------------------------------------------------------
def test_parse_command_forms():
    assert parse_command("!help", "AK").name == "help"
    assert parse_command("!AK On", "AK") == parse_command("!ak on", "AK")
    assert parse_command("AK start", "AK").args == ("start",)
    assert parse_command("ak stop", "AK").args == ("stop",)
    assert parse_command("!bot off", "AK").name == "ak"
    assert parse_command("!stickeron", "AK").args == ("on",)
    assert parse_command("!stickeroff", "AK").name == "sticker"
    assert parse_command("!sticker off", "AK").args == ("off",)
    assert (
        parse_command("@member !resetwarn", "AK") is None
    )  # prefix must lead; target comes from mention


def test_plain_sentences_and_old_slash_commands_are_not_commands():
    assert parse_command("ak on the table", "AK") is None
    assert parse_command("AK, what is RAG?", "AK") is None
    assert parse_command("/help", "AK") is None
    assert parse_command("hello", "AK") is None


# ---- on / off ----------------------------------------------------------
def test_ak_is_silent_in_a_group_until_an_admin_turns_it_on():
    stack = Stack()
    stack.send("!help")
    stack.send("hello AK")
    stack.sticker()
    assert stack.replies == []


def test_a_group_admin_can_turn_ak_on_by_command_or_by_saying_it():
    for phrase in ("!ak on", "!ak start", "AK on", "AK start", "!bot on"):
        stack = Stack()
        stack.as_admin(phrase)
        assert "now ON" in stack.replies[0], phrase
        stack.send("!help")
        assert "created by Abu Akasha" in stack.replies[-1]


def test_the_owner_can_turn_ak_on_even_if_not_a_group_admin():
    stack = Stack()
    stack.as_owner("!ak on")
    assert "now ON" in stack.replies[0]


def test_a_normal_member_cannot_turn_ak_on_or_off():
    stack = Stack()
    stack.send("!ak on")
    assert stack.replies == ["Only group admins can use this command."]
    enable(stack)
    stack.send("AK off")
    assert stack.replies == ["Only group admins can use this command."]
    stack.send("!help")
    assert len(stack.replies) == 2  # still on: help answered


def test_off_stops_everything_and_on_again_works():
    stack = Stack()
    enable(stack, sticker=True)
    stack.as_admin("!ak off")
    assert "now OFF" in stack.replies[-1]
    count = len(stack.replies)
    stack.send("!help")
    stack.sticker()
    assert len(stack.replies) == count and stack.adapter.deleted == []
    stack.as_admin("AK start")
    assert "now ON" in stack.replies[-1]


def test_turning_on_twice_says_already_on():
    stack = Stack()
    stack.as_admin("!ak on")
    stack.as_admin("!ak on")
    assert "already ON" in stack.replies[-1]


def test_the_state_survives_a_restart_because_it_is_in_the_database():
    stack = Stack()
    stack.as_admin("!ak on")
    from backend.whatsapp.message_router import build_router

    rebuilt = build_router(stack.adapter, stack.settings, stack.sessions)
    rebuilt.handle_event(stack.event("!help"))
    assert "created by Abu Akasha" in stack.replies[-1]


# ---- text of the help message ------------------------------------------
def test_help_introduces_ak_and_uses_the_bang_prefix():
    stack = Stack()
    enable(stack)
    stack.send("!help")
    text = stack.replies[0]
    assert "created by Abu Akasha" in text
    assert "notes, files and assignments" in text
    assert "keep this group disciplined" in text
    assert "!sticker on" in text and "/" not in text.replace("(or start) / !ak", "")


# ---- sticker protection ------------------------------------------------
def test_sticker_off_means_stickers_are_never_deleted():
    stack = Stack()
    enable(stack)
    stack.sticker()
    assert stack.adapter.deleted == [] and stack.replies == []


def test_sticker_on_deletes_and_warns_the_sender():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker(provider_message_id="STK1")
    assert stack.adapter.deleted == [(GROUP, "STK1", STUDENT_LID)]
    assert "Warning 1/3" in stack.replies[0]
    assert stack.adapter.sent_mentions[0] == [STUDENT_LID]
    assert warnings_of(stack) == 1


def test_gifs_are_treated_like_stickers():
    stack = Stack()
    enable(stack, sticker=True)
    stack.send(None, message_type="gif", provider_message_id="GIF1")
    assert stack.adapter.deleted[0][1] == "GIF1"


def test_third_warning_alerts_the_admins_and_does_not_remove_anyone():
    stack = Stack()
    enable(stack, sticker=True)
    for _ in range(STICKER_WARNING_LIMIT):
        stack.sticker()
    assert len(stack.adapter.deleted) == 3
    assert "Warning 3/3" in stack.replies[2]
    assert "Admins, you can decide" in stack.replies[3]


def test_admins_and_the_owner_may_send_stickers():
    stack = Stack()
    enable(stack, sticker=True)
    stack.as_admin(None, message_type="sticker")
    stack.as_owner(None, message_type="sticker")
    assert stack.adapter.deleted == []


def test_without_admin_rights_ak_does_not_try_to_delete():
    stack = Stack(bot_is_admin=False)
    enable(stack, sticker=True)
    stack.sticker()
    assert stack.adapter.deleted == [] and stack.replies == []


def test_sticker_on_warns_when_the_bot_is_not_admin():
    stack = Stack(bot_is_admin=False)
    stack.as_admin("!ak on")
    stack.as_admin("!sticker on")
    assert "not a group admin" in stack.replies[-1]


def test_a_failed_delete_does_not_add_a_warning():
    stack = Stack()
    enable(stack, sticker=True)
    stack.adapter.fail = True
    stack.sticker()
    assert warnings_of(stack) == 0


def test_a_member_is_counted_once_even_if_seen_as_phone_or_lid():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.sticker(
        sender_id=STUDENT_LID, sender_alt_id=None, raw_participant=STUDENT_LID
    )
    assert warnings_of(stack) == 2


def test_warnings_are_per_member():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.sticker(
        sender_id=STUDENT2_PN, sender_alt_id=STUDENT2_LID, raw_participant=STUDENT2_LID
    )
    assert warnings_of(stack) == 1 and warnings_of(stack, "923002222222") == 1


def test_a_normal_member_cannot_switch_stickers_on_or_off():
    stack = Stack()
    enable(stack)
    stack.send("!sticker on")
    assert stack.replies == ["Only group admins can use this command."]


def test_sticker_command_needs_on_or_off():
    stack = Stack()
    enable(stack)
    stack.as_admin("!sticker")
    assert "!sticker on or !sticker off" in stack.replies[0]


def test_stickeron_and_stickeroff_still_work():
    stack = Stack()
    enable(stack)
    stack.as_admin("!stickeron")
    stack.sticker()
    assert len(stack.adapter.deleted) == 1
    stack.as_admin("!stickeroff")
    stack.sticker()
    assert len(stack.adapter.deleted) == 1


# ---- resetwarn / status / greeting -----------------------------------
def test_resetwarn_clears_a_members_warnings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.sticker()
    assert warnings_of(stack) == 2
    stack.as_admin("!resetwarn", mentioned_ids=[STUDENT_LID])
    assert warnings_of(stack) == 0
    assert "cleared" in stack.replies[-1]


def test_resetwarn_works_on_a_replied_to_message_and_needs_a_target():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.as_admin("!resetwarn")
    assert "Mention the member" in stack.replies[-1]
    stack.as_admin("!resetwarn", quoted_sender_id=STUDENT_PN)
    assert warnings_of(stack) == 0


def test_a_member_cannot_reset_warnings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.send("!resetwarn", mentioned_ids=[STUDENT_LID])
    assert warnings_of(stack) == 1


def test_status_shows_the_group_settings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.send("!status")
    assert "ON (stickers and GIFs are deleted)" in stack.replies[0]
    assert "group admin: yes" in stack.replies[0]


def test_mention_reply_and_name_call_get_a_short_greeting_when_on():
    stack = Stack()
    enable(stack)
    stack.send("@AK hi", mentioned_ids=["777888999@lid"])
    stack.send("thanks", quoted_sender_id=ADMIN_LID.replace("555666777", "777888999"))
    stack.send("AK, what is RAG?")
    assert len(stack.replies) == 3 and "Type !help" in stack.replies[0]
    stack.send("anyone did the assignment?")
    stack.send("akhir kab tak submit karna hai?")
    stack.send("@Ali hi", mentioned_ids=["923111111111@s.whatsapp.net"])
    assert len(stack.replies) == 3


def test_old_slash_commands_and_unknown_commands_are_ignored():
    stack = Stack()
    enable(stack)
    stack.send("/help")
    stack.send("!dance")
    assert stack.replies == []


def test_own_messages_are_ignored():
    stack = Stack()
    enable(stack)
    stack.send(
        "!help",
        sender_id="923496447225@s.whatsapp.net",
        sender_alt_id=None,
        raw_participant=None,
    )
    assert stack.replies == []


def test_every_switch_and_deletion_is_written_to_the_audit_log():
    from sqlalchemy import select

    from backend.database import session_scope
    from backend.models.group import AuditLog

    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    with session_scope(stack.sessions) as session:
        actions = [row.action for row in session.scalars(select(AuditLog)).all()]
    assert actions == ["bot_on", "sticker_on", "delete_sticker"]


def test_replies_are_rate_limited_per_chat():
    stack = Stack()
    enable(stack)  # the "!ak on" reply already used one of the 5 allowed per minute
    for _ in range(9):
        stack.send("!help")
    assert len(stack.replies) == 4


def test_a_flood_of_stickers_is_always_deleted_even_when_warnings_are_capped():
    stack = Stack()
    enable(stack, sticker=True)
    for _ in range(15):
        stack.sticker()
    assert len(stack.adapter.deleted) == 15
    assert len(stack.replies) <= 10 + 1  # warnings are capped, deletions are not


def test_a_failing_adapter_never_crashes_the_handler():
    stack = Stack()
    enable(stack)
    stack.adapter.fail = True
    stack.send("!help")
    assert stack.replies == []
