from backend.agent.replies import ONLY_ADMINS, ONLY_OWNER
from backend.services import group_service
from backend.whatsapp.adapter import AdapterError
from backend.whatsapp.group_handler import GROUPSTATUS_WARNING_LIMIT, parse_command
from tests.helpers import (
    ADMIN_LID,
    BOT_LID,
    GROUP,
    OWNER_LID,
    OWNER_PN,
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
    stack.as_owner("!ak on")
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


def test_the_owner_can_turn_ak_on_by_command_or_by_saying_it():
    for phrase in ("!ak on", "!ak start", "AK on", "AK start", "!bot on"):
        stack = Stack()
        stack.as_owner(phrase)
        assert "now ON" in stack.replies[0], phrase
        stack.send("!help")
        assert "created by Abu Akasha" in stack.replies[-1]


def test_the_owner_can_turn_ak_on_even_if_not_a_group_admin():
    stack = Stack()
    stack.as_owner("!ak on")
    assert "now ON" in stack.replies[0]


def test_nobody_but_the_owner_can_turn_ak_on():
    stack = Stack()
    stack.send("!ak on")
    stack.as_admin("!ak on")
    stack.as_admin("AK start")
    assert stack.replies == [ONLY_OWNER] * 3
    stack.send("!help")  # AK is still OFF in this group, so it stays silent
    assert len(stack.replies) == 3


def test_nobody_but_the_owner_can_turn_ak_off():
    stack = Stack()
    enable(stack)
    stack.send("AK off")
    stack.as_admin("!ak off")
    assert stack.replies == [
        ONLY_OWNER,
        ONLY_OWNER,
    ]  # enable() had cleared the earlier replies
    stack.send("!help")
    assert "created by Abu Akasha" in stack.replies[-1]  # still ON


def test_off_stops_everything_and_on_again_works():
    stack = Stack()
    enable(stack, sticker=True)
    stack.as_owner("!ak off")
    assert "now OFF" in stack.replies[-1]
    count = len(stack.replies)
    stack.send("!help")
    stack.sticker()
    assert len(stack.replies) == count and stack.adapter.deleted == []
    stack.as_owner("AK start")
    assert "now ON" in stack.replies[-1]


def test_turning_on_twice_says_already_on():
    stack = Stack()
    stack.as_owner("!ak on")
    stack.as_owner("!ak on")
    assert "already ON" in stack.replies[-1]


def test_the_state_survives_a_restart_because_it_is_in_the_database():
    stack = Stack()
    stack.as_owner("!ak on")
    from backend.whatsapp.message_router import build_router

    rebuilt = build_router(stack.adapter, stack.settings, stack.sessions, stack.qa)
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
    assert "!sticker on" in text
    assert "/help" not in text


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
    assert "Warning 1/5" in stack.replies[0]  # stickers: 5 warnings
    assert stack.adapter.sent_mentions[0] == [STUDENT_LID]
    assert warnings_of(stack) == 1


def test_gifs_are_treated_like_stickers():
    stack = Stack()
    enable(stack, sticker=True)
    stack.send(None, message_type="gif", provider_message_id="GIF1")
    assert stack.adapter.deleted[0][1] == "GIF1"


def test_group_status_second_warning_removes_the_member():
    stack = Stack()
    enable(stack)
    stack.as_admin("!groupstatus on")
    stack.adapter.sent.clear()
    for _ in range(GROUPSTATUS_WARNING_LIMIT):
        group_status(stack)
    assert len(stack.adapter.deleted) == 2
    assert "Warning 1/2" in stack.replies[0]
    assert "Warning 2/2" in stack.replies[1]
    assert "has been removed from the group after 2 warnings" in stack.replies[2]
    assert "posting group status" in stack.replies[2]
    assert len(stack.adapter.removed) == 1


def test_sticker_warnings_do_not_count_towards_the_group_status_kick():
    from backend.database import session_scope

    stack = Stack()
    enable(stack, sticker=True)
    stack.as_admin("!groupstatus on")
    for _ in range(4):
        stack.sticker()  # 4 sticker warnings: still below the sticker limit of 5
    group_status(stack)  # the 1st group status warning: nobody is removed
    assert stack.adapter.removed == []
    with session_scope(stack.sessions) as session:
        assert (
            group_service.get_warnings(session, GROUP, "923001234567", "groupstatus")
            == 1
        )
    assert warnings_of(stack) == 4  # the sticker count is untouched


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
    stack.as_owner("!ak on")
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
    assert stack.replies == [ONLY_ADMINS]


def test_sticker_command_needs_on_or_off():
    stack = Stack()
    enable(stack)
    stack.as_admin("!sticker")
    assert "!sticker on" in stack.replies[0] and "!sticker off" in stack.replies[0]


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
    assert "Stickers and GIFs: 🛡️ ON" in stack.replies[0]
    assert "group admin: ✅ yes" in stack.replies[0]


def test_tagging_replying_to_or_calling_ak_no_longer_sends_a_greeting():
    stack = Stack()
    enable(stack)
    stack.send("@AK hi", mentioned_ids=["777888999@lid"])  # a tag
    stack.send("thanks", quoted_sender_id=ADMIN_LID.replace("555666777", "777888999"))  # a reply to AK
    stack.send("AK, what is RAG?")  # the name
    stack.send("anyone did the assignment?")
    stack.send("@Ali hi", mentioned_ids=["923111111111@s.whatsapp.net"])
    assert stack.replies == []  # silence: no greeting, and AI Chat is off here
    assert stack.chat_llm.calls == []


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


def test_replies_to_members_are_rate_limited_per_chat():
    stack = Stack()
    enable(stack)  # the admin's "!ak on" uses the admin allowance, not the members' one
    for _ in range(9):
        stack.send("!help")
    assert len(stack.replies) == 5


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


# ---- !kick -------------------------------------------------------------
def test_admin_can_remove_a_member_by_mention():
    stack = Stack()
    enable(stack)
    stack.as_admin("!kick", mentioned_ids=[STUDENT_LID])
    assert stack.adapter.removed == [(GROUP, STUDENT_LID)]
    assert "Removed" in stack.replies[-1]
    assert stack.adapter.sent_mentions[-1] == [STUDENT_LID]


def test_kick_by_replying_uses_the_groups_own_id_for_the_person():
    stack = Stack()
    enable(stack)
    stack.as_admin(
        "!kick", quoted_sender_id=STUDENT_PN
    )  # replied-to author seen as a phone number
    assert stack.adapter.removed == [
        (GROUP, STUDENT_LID)
    ]  # removed using the ID the group knows


def test_kick_clears_the_removed_members_warnings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    assert warnings_of(stack) == 1
    stack.as_admin("!kick", mentioned_ids=[STUDENT_LID])
    assert warnings_of(stack) == 0


def test_a_normal_member_cannot_remove_anyone():
    stack = Stack()
    enable(stack)
    stack.send("!kick", mentioned_ids=[STUDENT2_LID])
    assert stack.adapter.removed == [] and stack.replies == [ONLY_ADMINS]


def test_kick_refuses_admins_the_bot_itself_and_the_owner():
    stack = Stack()
    enable(stack)
    stack.as_admin("!kick", mentioned_ids=[ADMIN_LID])
    stack.as_admin("!kick", mentioned_ids=[BOT_LID])
    stack.as_admin("!kick", mentioned_ids=[OWNER_LID])
    assert stack.adapter.removed == []
    assert "another group admin" in stack.replies[0]
    assert "myself" in stack.replies[1]
    assert "my owner" in stack.replies[2]


def test_kick_needs_a_target_an_existing_member_and_bot_admin_rights():
    stack = Stack()
    enable(stack)
    stack.as_admin("!kick")
    assert "Mention the member" in stack.replies[-1]
    stack.as_admin("!kick", mentioned_ids=["424242@lid"])
    assert "cannot find" in stack.replies[-1]
    weak = Stack(bot_is_admin=False)
    enable(weak)
    weak.as_admin("!kick", mentioned_ids=[STUDENT_LID])
    assert "need to be a group admin" in weak.replies[-1] and weak.adapter.removed == []


def test_kick_reports_a_refusal_or_a_failure_honestly_and_logs_it():
    from sqlalchemy import select

    from backend.database import session_scope
    from backend.models.group import AuditLog

    stack = Stack()
    enable(stack)
    stack.adapter.remove_status = "403"
    stack.as_admin("!kick", mentioned_ids=[STUDENT_LID])
    assert "did not remove them (code 403)" in stack.replies[-1]

    def broken(chat_id, member_id):
        raise AdapterError("WhatsApp is not reachable")

    stack.adapter.remove_member = broken  # only this action fails, replies still work
    stack.as_admin("!kick", mentioned_ids=[STUDENT_LID])
    assert "could not remove" in stack.replies[-1]
    with session_scope(stack.sessions) as session:
        outcomes = [
            r.outcome
            for r in session.scalars(select(AuditLog)).all()
            if r.action == "kick"
        ]
    assert outcomes == ["refused 403", "failed"]


# ---- !add --------------------------------------------------------------
def test_admin_can_add_a_member_by_number_in_any_written_form():
    for text in (
        "!add 923001234567",
        "!add +92 300 1234567",
        "!add +92-300-1234567".replace("-", " "),
    ):
        stack = Stack()
        enable(stack)
        stack.as_admin(text)
        assert stack.adapter.added == [(GROUP, "923001234567")], text
        assert "Added" in stack.replies[-1]


def test_add_needs_the_country_code():
    stack = Stack()
    enable(stack)
    for text in ("!add", "!add 03001234567", "!add 123", "!add abc"):
        stack.as_admin(text)
    assert stack.adapter.added == []
    assert all("country code" in reply for reply in stack.replies)


def test_add_is_for_admins_and_needs_bot_admin_rights():
    stack = Stack()
    enable(stack)
    stack.send("!add 923001234567")
    assert stack.adapter.added == [] and stack.replies == [ONLY_ADMINS]
    weak = Stack(bot_is_admin=False)
    enable(weak)
    weak.as_admin("!add 923001234567")
    assert weak.adapter.added == [] and "need to be a group admin" in weak.replies[-1]


def test_add_explains_what_whatsapp_answered_and_hides_the_full_number_in_the_log():
    from sqlalchemy import select

    from backend.database import session_scope
    from backend.models.group import AuditLog

    stack = Stack()
    enable(stack)
    stack.adapter.add_status = "409"
    stack.as_admin("!add 923001234567")
    assert "already in this group" in stack.replies[-1]
    stack.adapter.add_status = "403"
    stack.as_admin("!add 923001234567")
    assert "code 403" in stack.replies[-1] and "invited" in stack.replies[-1]
    with session_scope(stack.sessions) as session:
        rows = [r for r in session.scalars(select(AuditLog)).all() if r.action == "add"]
    assert {r.target for r in rows} == {"***4567"}
    assert [r.outcome for r in rows] == ["refused 409", "refused 403"]


# ---- !open / !close ------------------------------------------------------
def test_admin_can_close_and_open_the_group():
    stack = Stack()
    enable(stack)
    stack.as_admin("!close")
    stack.as_admin("!open")
    assert stack.adapter.closed_calls == [(GROUP, True), (GROUP, False)]
    assert "closed" in stack.replies[-2] and "open" in stack.replies[-1]


def test_open_close_is_for_admins_with_a_bot_that_is_admin():
    stack = Stack()
    enable(stack)
    stack.send("!close")
    assert stack.adapter.closed_calls == []
    weak = Stack(bot_is_admin=False)
    enable(weak)
    weak.as_admin("!close")
    assert (
        weak.adapter.closed_calls == []
        and "need to be a group admin" in weak.replies[-1]
    )


# ---- group status --------------------------------------------------------
def group_status(stack: Stack, **overrides) -> None:
    stack.send(None, message_type="group_status", **overrides)


def test_group_status_posts_are_allowed_until_an_admin_turns_the_rule_on():
    stack = Stack()
    enable(stack)
    group_status(stack, provider_message_id="GS1")
    assert stack.adapter.deleted == [] and stack.replies == []


def test_group_status_on_deletes_the_post_and_warns_the_member():
    stack = Stack()
    enable(stack)
    stack.as_admin("!groupstatus on")
    assert "Group status protection is now ON" in stack.replies[-1]
    stack.adapter.sent.clear()
    group_status(stack, provider_message_id="GS2")
    assert stack.adapter.deleted == [(GROUP, "GS2", STUDENT_LID)]
    assert (
        "Group status posts are not allowed" in stack.replies[0]
        and "1/2" in stack.replies[0]
    )


def test_admins_may_post_group_status_and_off_allows_it_again():
    stack = Stack()
    enable(stack)
    stack.as_admin("!groupstatus on")
    stack.as_admin(None, message_type="group_status")
    assert stack.adapter.deleted == []
    stack.as_admin("!groupstatuson")
    stack.as_admin("!groupstatusoff")
    group_status(stack)
    assert stack.adapter.deleted == []


def test_sticker_and_group_status_rules_are_independent_with_separate_warnings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()  # sticker rule is on: deleted
    group_status(stack)  # group status rule is off: allowed
    assert len(stack.adapter.deleted) == 1
    stack.as_admin("!groupstatus on")
    group_status(stack)
    assert len(stack.adapter.deleted) == 2
    assert warnings_of(stack) == 1  # only the sticker counted under "sticker"


def test_only_admins_can_switch_the_group_status_rule():
    stack = Stack()
    enable(stack)
    stack.send("!groupstatus on")
    assert stack.replies == [ONLY_ADMINS]


def test_status_shows_both_rules_and_help_lists_every_command():
    stack = Stack()
    enable(stack, sticker=True)
    stack.send("!status")
    assert "Stickers and GIFs: 🛡️ ON" in stack.replies[0]
    assert "Group status posts: ✅ OFF" in stack.replies[0]
    stack.send("!help")
    for word in (
        "!kick",
        "!add",
        "!close",
        "!open",
        "!groupstatus",
        "!sticker",
        "!resetwarn",
        "!warn",
        "!showwarn",
        "!showallwarn",
        "!status",
    ):
        assert word in stack.replies[1], word


def test_a_busy_admin_always_gets_an_answer_but_members_are_still_limited():
    stack = Stack()
    stack.as_owner("!ak on")
    for command in (
        "!status",
        "!close",
        "!open",
        "!sticker on",
        "!groupstatus on",
        "!sticker off",
        "!groupstatus off",
    ):
        stack.as_admin(command)
    assert (
        len(stack.replies) == 8
    )  # every admin command was answered, well past 5 in a minute
    for _ in range(9):
        stack.send("!help")  # a member spamming !help
    assert len(stack.replies) - 8 <= 5

# ---- !warn, !showwarn, !showallwarn ---------------------------------------------------
def warn_count(stack: Stack, kind: str, user: str = "923001234567") -> int:
    from backend.database import session_scope

    with session_scope(stack.sessions) as session:
        return group_service.get_warnings(session, GROUP, user, kind)


def test_warn_gives_a_warning_and_the_third_removes_the_member():
    stack = Stack()
    enable(stack)
    stack.as_admin("!warn", mentioned_ids=[STUDENT_LID])
    assert warn_count(stack, "warn") == 1
    assert "Warning 1/3" in stack.replies[-1]
    stack.as_admin("!warn", mentioned_ids=[STUDENT_LID])
    assert "Warning 2/3" in stack.replies[-1]
    assert stack.adapter.removed == []
    stack.as_admin("!warn", mentioned_ids=[STUDENT_LID])
    assert "Warning 3/3" in stack.replies[-2]
    assert "removed from the group after 3 warnings" in stack.replies[-1]
    assert len(stack.adapter.removed) == 1
    assert stack.adapter.removed[0][1] == STUDENT_LID  # the warned member, not the admin
    assert warn_count(stack, "warn") == 0  # a fresh start


def test_warn_works_on_a_replied_to_message_and_needs_a_target():
    stack = Stack()
    enable(stack)
    stack.as_admin("!warn")
    assert "Mention the member" in stack.replies[-1]
    stack.as_admin("!warn", quoted_sender_id=STUDENT_PN)
    assert warn_count(stack, "warn") == 1


def test_a_member_cannot_warn():
    stack = Stack()
    enable(stack)
    stack.send("!warn", mentioned_ids=[STUDENT2_LID])
    assert stack.replies == [ONLY_ADMINS]


def test_warn_never_touches_admins_the_owner_or_the_bot():
    stack = Stack()
    enable(stack)
    for target in (ADMIN_LID, OWNER_LID, BOT_LID):
        stack.as_admin("!warn", mentioned_ids=[target])
        assert "cannot warn" in stack.replies[-1]
    assert stack.adapter.removed == []


def test_warn_counts_separately_from_stickers_and_status():
    stack = Stack()
    enable(stack, sticker=True)
    stack.sticker()
    stack.sticker()
    stack.as_admin("!warn", mentioned_ids=[STUDENT_LID])
    assert warnings_of(stack) == 2  # sticker count untouched
    assert warn_count(stack, "warn") == 1


def test_showwarn_lists_sticker_status_and_admin_warnings():
    stack = Stack()
    enable(stack, sticker=True)
    stack.as_admin("!groupstatus on")
    stack.sticker()
    group_status(stack)
    stack.as_admin("!warn", mentioned_ids=[STUDENT_LID])
    stack.as_admin("!showwarn", mentioned_ids=[STUDENT_LID])
    text = stack.replies[-1]
    assert "Stickers / GIFs: *1/5*" in text
    assert "Group status posts: *1/2*" in text
    assert "Admin warnings (!warn): *1/3*" in text
    assert "*Total:* 3" in text


def test_showwarn_for_a_clean_member_and_for_non_admins():
    stack = Stack()
    enable(stack)
    stack.as_admin("!showwarn", mentioned_ids=[STUDENT_LID])
    assert "has no warnings" in stack.replies[-1]
    stack.as_admin("!showwarn")
    assert "Mention the member" in stack.replies[-1]
    stack.send("!showwarn", mentioned_ids=[STUDENT_LID])
    assert stack.replies[-1] == ONLY_ADMINS


def test_showallwarn_lists_every_warned_member_most_warnings_first():
    stack = Stack()
    enable(stack, sticker=True)
    stack.as_admin("!showallwarn")
    assert "Nobody has any warnings" in stack.replies[-1]
    stack.as_admin("!warn", mentioned_ids=[STUDENT2_LID])
    stack.sticker()
    stack.sticker()
    stack.as_admin("!showallwarn")
    text = stack.replies[-1]
    assert text.index("111222333444555") < text.index("999000111222")
    assert "Stickers / GIFs: 2" in text and "Admin warnings (!warn): 1" in text
    stack.send("!showallwarn")
    assert stack.replies[-1] == ONLY_ADMINS


# ---- reactions: ✅ on every command AK accepts, ❌ on one it refuses ----------------------
def test_every_accepted_command_gets_a_check_mark():
    stack = Stack()
    owner_on = stack.event("!ak on", sender_id=OWNER_PN, sender_alt_id=None, raw_participant=None)
    stack.router.handle_event(owner_on)
    assert stack.adapter.reactions == [(GROUP, owner_on.provider_message_id, "✅")]
    for text in ("!help", "!status"):
        event = stack.event(text)
        stack.router.handle_event(event)
        assert stack.adapter.reactions[-1] == (GROUP, event.provider_message_id, "✅")


def test_a_command_that_is_refused_gets_a_cross_instead():
    stack = Stack()
    enable(stack)
    stack.adapter.reactions.clear()
    not_allowed = stack.event("!kick", mentioned_ids=[STUDENT2_LID])  # a member cannot kick
    stack.router.handle_event(not_allowed)
    stack.as_admin("!resetwarn")  # an admin, but nobody is named
    stack.as_admin("!sticker maybe")  # wrong usage
    assert stack.adapter.reactions[0] == (GROUP, not_allowed.provider_message_id, "❌")
    assert [r[2] for r in stack.adapter.reactions] == ["❌", "❌", "❌"]


def test_no_reaction_for_ordinary_messages_unknown_commands_or_a_silent_group():
    stack = Stack()
    stack.send("!help")  # AK is still OFF in this group
    assert stack.adapter.reactions == []
    enable(stack)
    stack.adapter.reactions.clear()  # the ✅ on the owner's "!ak on"
    stack.send("hello everyone")
    stack.send("!nonsense")
    stack.sticker()
    assert stack.adapter.reactions == []


def test_a_failing_reaction_never_stops_the_command():
    stack = Stack()
    enable(stack)

    def broken(*args, **kwargs):
        raise AdapterError("adapter said 403: action_disabled")

    stack.adapter.react = broken
    stack.send("!help")
    assert "!help" in stack.replies[-1]