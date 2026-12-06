"""!tagall: a bold heading and the admin's text are visible; everyone is notified through
hidden mentions, so no names or numbers are shown."""

from sqlalchemy import select

from backend.agent import replies
from backend.database import session_scope
from backend.models.group import AuditLog
from backend.whatsapp.adapter import AdapterError
from tests.helpers import BOT_LID, GROUP, STUDENT_LID, Stack, group_info

GROUP_B = "120363000000000002@g.us"


def ready() -> Stack:
    stack = Stack()
    stack.as_owner("!ak on")
    stack.adapter.sent.clear()
    stack.adapter.sent_mentions.clear()
    stack.adapter.sent_hidden_mentions.clear()
    return stack


def everyone_but_the_bot(chat_id: str = GROUP) -> list[str]:
    info = group_info()
    return [p["id"] for p in info["participants"] if p["id"] != BOT_LID]


def test_the_message_is_only_the_heading_and_the_announcement():
    stack = ready()
    stack.as_admin("!tagall Class starts at 9 tomorrow")
    assert stack.replies == ["*IMPORTANT Announcement*\n\nClass starts at 9 tomorrow"]


def test_every_member_except_the_bot_is_notified_without_being_shown():
    stack = ready()
    stack.as_admin("!tagall Exam on Monday")
    text = stack.replies[-1]
    hidden = stack.adapter.sent_hidden_mentions[-1]
    assert sorted(hidden) == sorted(everyone_but_the_bot())
    assert BOT_LID not in hidden
    assert stack.adapter.sent_mentions[-1] == []  # no visible mentions at all
    assert "@" not in text
    for member in hidden:  # no username, id or phone number appears in the text
        assert member.split("@")[0] not in text
    for person in group_info()["participants"]:
        assert person["phone_number"].split("@")[0] not in text


def test_members_cannot_use_it():
    stack = ready()
    stack.send("!tagall Hello everyone")  # a normal member
    assert stack.replies == [replies.ONLY_ADMINS]
    assert stack.adapter.sent_hidden_mentions[-1] == []


def test_the_owner_and_group_admins_can_use_it():
    owner = ready()
    owner.as_owner("!tagall From the owner")  # the owner is not a WhatsApp admin here
    assert owner.replies == ["*IMPORTANT Announcement*\n\nFrom the owner"]
    admin = ready()
    admin.as_admin("!tagall From an admin")
    assert admin.replies == ["*IMPORTANT Announcement*\n\nFrom an admin"]


def test_the_original_text_is_kept_exactly():
    stack = ready()
    original = "Class ka waqt SUBAH 9:00 baje hai!\nدوسری لائن: امتحان ✅\n  Bring ID-Cards (CS301) & pens."
    stack.as_admin("!tagall " + original)
    assert stack.replies[-1] == "*IMPORTANT Announcement*\n\n" + original


def test_the_command_name_is_case_insensitive_but_the_text_is_untouched():
    stack = ready()
    stack.as_admin("!TagAll Keep THIS Case")
    assert stack.replies[-1].endswith("\n\nKeep THIS Case")


def test_an_empty_announcement_explains_how_to_write_one():
    stack = ready()
    stack.as_admin("!tagall")
    stack.as_admin("!tagall   ")
    assert stack.replies == [replies.tagall_usage()] * 2
    assert stack.adapter.sent_hidden_mentions[-1] == []


def test_very_long_announcements_are_refused_but_the_limit_itself_is_allowed():
    stack = ready()
    stack.as_admin("!tagall " + "x" * 3901)
    assert stack.replies == [replies.tagall_too_long(3900)]
    stack.as_admin("!tagall " + "y" * 3900)
    assert stack.replies[-1].endswith("y" * 3900) and len(stack.replies[-1]) <= 4000


def test_a_second_announcement_within_a_minute_is_held_back():
    stack = ready()
    stack.as_admin("!tagall First")
    stack.as_admin("!tagall Second")
    assert stack.replies == ["*IMPORTANT Announcement*\n\nFirst", replies.tagall_wait()]
    assert len([h for h in stack.adapter.sent_hidden_mentions if h]) == 1


def test_each_group_has_its_own_cooldown():
    stack = ready()
    stack.adapter.groups[GROUP_B] = {**group_info(), "chat_id": GROUP_B}
    stack.as_owner("!ak on", chat_id=GROUP_B)
    stack.as_admin("!tagall One")
    stack.as_admin("!tagall Two", chat_id=GROUP_B)
    assert [chat for chat, text in stack.adapter.sent if "IMPORTANT" in text] == [
        GROUP,
        GROUP_B,
    ]


def test_a_big_group_is_notified_in_full_not_just_the_first_twenty():
    stack = ready()
    crowd = [
        {
            "id": f"{100000 + n}@lid",
            "lid": f"{100000 + n}@lid",
            "phone_number": f"9230000{n:05d}@s.whatsapp.net",
            "admin": None,
        }
        for n in range(500)
    ]
    stack.adapter.groups[GROUP]["participants"].extend(crowd)
    stack.as_admin("!tagall Everyone please read")
    hidden = stack.adapter.sent_hidden_mentions[-1]
    assert len(hidden) == len(everyone_but_the_bot()) + 500 > 20
    assert len(set(hidden)) == len(hidden)


def test_the_member_list_is_fresh_so_new_members_are_included():
    stack = ready()
    stack.as_admin("!tagall Before")
    stack.adapter.groups[GROUP]["participants"].append(
        {
            "id": "999000111@lid",
            "lid": "999000111@lid",
            "phone_number": "923009990001@s.whatsapp.net",
            "admin": None,
        }
    )
    stack.router._groups._tagall_limiter = type(stack.router._groups._tagall_limiter)(
        1, 60
    )
    stack.as_admin("!tagall After")
    assert "999000111@lid" in stack.adapter.sent_hidden_mentions[-1]


def test_a_failed_send_is_reported_and_logged():
    stack = ready()
    real = stack.adapter.send_text

    def refuse_hidden(chat_id, text, mentions=None, hidden_mentions=None):
        if hidden_mentions:
            raise AdapterError("WhatsApp refused")
        return real(chat_id, text, mentions)

    stack.adapter.send_text = refuse_hidden
    stack.as_admin("!tagall Hello")
    assert stack.replies == [replies.tagall_failed()]
    with session_scope(stack.sessions) as session:
        rows = [
            (a.action, a.outcome)
            for a in session.scalars(select(AuditLog))
            if a.action == "tagall"
        ]
    assert rows == [("tagall", "failed: send")]


def test_an_unreadable_member_list_sends_nothing_and_says_so():
    stack = ready()
    del stack.adapter.groups[GROUP]
    stack.as_owner("!tagall Hello")  # the owner needs no admin lookup
    assert stack.replies == [replies.tagall_failed()]
    assert all(h == [] for h in stack.adapter.sent_hidden_mentions)


def test_a_successful_announcement_is_written_to_the_audit_log():
    stack = ready()
    stack.as_admin("!tagall Hello")
    with session_scope(stack.sessions) as session:
        rows = [
            (a.action, a.target, a.outcome)
            for a in session.scalars(select(AuditLog))
            if a.action == "tagall"
        ]
    assert rows == [("tagall", str(len(everyone_but_the_bot())), "ok")]


def test_it_is_silent_when_ak_is_off():
    stack = Stack()
    stack.as_admin("!tagall Hello")
    assert stack.replies == []


def test_existing_mentions_still_work_next_to_hidden_ones():
    stack = ready()
    stack.as_admin("!sticker on")
    stack.sticker()
    assert stack.adapter.sent_mentions[-1] == [
        STUDENT_LID
    ]  # a normal warning still tags the member