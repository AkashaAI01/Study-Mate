"""Stickers and GIFs: delete, warn, and remove the member at the 5th warning."""

from sqlalchemy import select

from backend.database import session_scope
from backend.models.group import AuditLog
from backend.services import group_service
from backend.whatsapp.adapter import AdapterError
from tests.helpers import (
    ADMIN_LID,
    ADMIN_PN,
    BOT_LID,
    BOT_PN,
    GROUP,
    OWNER_LID,
    OWNER_PN,
    STUDENT2_LID,
    STUDENT2_PN,
    STUDENT_LID,
    Stack,
    group_info,
)
from tests.test_group_handler import enable, warnings_of

GROUP_B = "120363000000000002@g.us"
STUDENT2 = "923002222222"


def ready() -> Stack:
    stack = Stack()
    enable(stack, sticker=True)
    return stack


def student2_sticker(stack: Stack, **extra) -> None:
    stack.sticker(
        sender_id=STUDENT2_PN,
        sender_alt_id=STUDENT2_LID,
        raw_participant=STUDENT2_LID,
        **extra,
    )


def audit_actions(stack: Stack) -> list[tuple[str, str]]:
    with session_scope(stack.sessions) as session:
        return [(a.action, a.outcome) for a in session.scalars(select(AuditLog))]


def test_the_first_four_warnings_do_not_remove_anyone():
    stack = ready()
    for _ in range(4):
        stack.sticker()
    assert len(stack.adapter.deleted) == 4
    assert "Warning 4/5" in stack.replies[3]
    assert stack.adapter.removed == []
    assert warnings_of(stack) == 4


def test_the_fifth_warning_removes_the_member_and_explains_why():
    stack = ready()
    for _ in range(5):
        stack.sticker()
    assert stack.adapter.removed == [(GROUP, STUDENT_LID)]
    assert "Warning 5/5" in stack.replies[4]
    notice = stack.replies[5]
    assert "has been removed from the group after 5 warnings" in notice
    assert "stickers or GIFs" in notice
    assert stack.adapter.sent_mentions[5] == [STUDENT_LID]
    assert warnings_of(stack) == 0  # a fresh start if they are ever added back
    assert ("autokick", "ok") in audit_actions(stack)


def test_gifs_count_towards_the_same_five_warnings():
    stack = ready()
    for _ in range(3):
        stack.sticker()
    for _ in range(2):
        stack.send(None, message_type="gif")
    assert stack.adapter.removed == [(GROUP, STUDENT_LID)]


def test_warnings_are_counted_separately_for_each_member():
    stack = ready()
    for _ in range(4):
        stack.sticker()
        student2_sticker(stack)
    assert stack.adapter.removed == []
    student2_sticker(stack)  # only the second member reaches five
    assert stack.adapter.removed == [(GROUP, STUDENT2_LID)]
    assert warnings_of(stack) == 4  # the first member's count is untouched
    assert warnings_of(stack, STUDENT2) == 0


def test_warnings_are_counted_separately_for_each_group():
    stack = ready()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.as_admin("!sticker on", chat_id=GROUP_B)
    stack.adapter.sent.clear()
    for _ in range(4):
        stack.sticker()
        stack.sticker(chat_id=GROUP_B)
    assert stack.adapter.removed == []
    stack.sticker(chat_id=GROUP_B)  # the fifth in group B only
    assert stack.adapter.removed == [(GROUP_B, STUDENT_LID)]
    with session_scope(stack.sessions) as session:
        assert (
            group_service.get_warnings(session, GROUP, "923001234567", "sticker") == 4
        )


def test_resetwarn_still_clears_the_count_so_the_member_is_not_removed():
    stack = ready()
    for _ in range(4):
        stack.sticker()
    stack.as_admin("!resetwarn", mentioned_ids=[STUDENT_LID])
    assert warnings_of(stack) == 0
    for _ in range(4):
        stack.sticker()
    assert stack.adapter.removed == []


def test_admins_and_the_owner_are_never_warned_or_removed():
    stack = ready()
    for _ in range(8):
        stack.as_admin(None, message_type="sticker")
        stack.as_owner(None, message_type="sticker")
    assert stack.adapter.deleted == [] and stack.adapter.removed == []


# ---- when AK cannot remove the member --------------------------------------------------
def test_a_refused_removal_alerts_the_group_admins():
    stack = ready()
    stack.adapter.remove_status = "403"  # WhatsApp says no
    for _ in range(5):
        stack.sticker()
    assert stack.adapter.removed == [(GROUP, STUDENT_LID)]  # it did try
    alert = stack.replies[-1]
    assert "could not remove" in alert and "remove them by hand" in alert
    assert ADMIN_LID in stack.adapter.sent_mentions[-1]
    assert STUDENT_LID in stack.adapter.sent_mentions[-1]
    assert "@" + ADMIN_LID.split("@")[0] in alert
    assert warnings_of(stack) == 5  # not reset: nothing was removed
    assert any(outcome.startswith("failed") for _, outcome in audit_actions(stack))


def test_an_adapter_error_while_removing_alerts_the_group_admins():
    stack = ready()

    def broken(*args, **kwargs):
        raise AdapterError("WhatsApp is not reachable")

    stack.adapter.remove_member = broken
    for _ in range(5):
        stack.sticker()
    assert "could not remove" in stack.replies[-1]
    assert ADMIN_LID in stack.adapter.sent_mentions[-1]


def test_the_removal_is_tried_again_on_the_next_sticker():
    stack = ready()
    stack.adapter.remove_status = "403"
    for _ in range(5):
        stack.sticker()
    stack.adapter.remove_status = "200"  # AK was made an admin in the meantime
    stack.sticker()
    assert len(stack.adapter.removed) == 2
    assert "has been removed" in stack.replies[-1]
    assert warnings_of(stack) == 0
    assert "Warning 5/5" in stack.replies[-2]  # the 6th is shown as 5/5, never 6/5


def test_nothing_happens_if_the_member_already_left():
    stack = ready()
    for _ in range(4):
        stack.sticker()
    people = stack.adapter.groups[GROUP]["participants"]
    stack.adapter.groups[GROUP]["participants"] = [
        p for p in people if p["id"] != STUDENT_LID
    ]
    stack.router._groups._admins._cache.clear()
    stack.sticker()
    assert stack.adapter.removed == []
    assert "could not remove" not in stack.replies[-1]


def test_the_alert_never_mentions_the_bot_or_more_than_the_adapter_allows():
    stack = ready()
    stack.adapter.remove_status = "403"
    for _ in range(5):
        stack.sticker()
    mentions = stack.adapter.sent_mentions[-1]
    assert len(mentions) <= 20
    assert all(not m.startswith("777888999") for m in mentions)  # not the bot
    assert OWNER_LID not in mentions  # the owner is not a WhatsApp admin in this group


# ---- the safety net inside the removal itself -------------------------------------------
def _try_to_remove(stack: Stack, **sender) -> None:
    """Call the removal directly for someone who should never be removed. (Normally admins
    and the owner never even get warnings, so this checks the safety net on its own.)"""
    event = stack.event(None, message_type="sticker", **sender)
    handler = stack.router._groups
    with session_scope(stack.sessions) as session:
        handler._auto_kick(event, session, "somebody", sender["raw_participant"], 5)


def test_an_admin_is_never_removed_even_if_the_removal_is_called_for_them():
    stack = ready()
    _try_to_remove(
        stack, sender_id=ADMIN_PN, sender_alt_id=ADMIN_LID, raw_participant=ADMIN_LID
    )
    assert stack.adapter.removed == []
    assert "could not remove" in stack.replies[-1]  # the admins are told instead


def test_the_owner_is_never_removed_even_if_the_removal_is_called_for_them():
    stack = ready()
    _try_to_remove(
        stack, sender_id=OWNER_PN, sender_alt_id=OWNER_LID, raw_participant=OWNER_LID
    )
    assert stack.adapter.removed == []


def test_the_bot_itself_is_never_removed():
    stack = ready()
    _try_to_remove(
        stack, sender_id=BOT_PN, sender_alt_id=BOT_LID, raw_participant=BOT_LID
    )
    assert stack.adapter.removed == []