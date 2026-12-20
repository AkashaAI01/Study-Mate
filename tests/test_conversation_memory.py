"""AK's memory: stored once, limited, separated per chat, and forgotten on time."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import sessionmaker

from backend.core import scheduler as scheduler_module
from backend.database import init_db, make_engine, session_scope
from backend.models.message import ChatMessage, MemberName
from backend.services.conversation_memory import ConversationMemory

CHAT_A = "120363000000000001@g.us"
CHAT_B = "120363000000000002@g.us"


@pytest.fixture
def sessions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'memory.db'}")  # a real file: WAL and threads
    init_db(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def put(memory, session, chat=CHAT_A, message_id="M1", text="hello", sender="ali", **extra):
    return memory.record(
        session,
        chat_id=chat,
        provider_message_id=message_id,
        sender_key=sender,
        sender_name=extra.pop("sender_name", None),
        sender_role=extra.pop("sender_role", "member"),
        message_type=extra.pop("message_type", "text"),
        text=text,
        **extra,
    )


def test_a_message_is_stored_once_even_if_delivered_twice(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        assert put(memory, session) is True
        assert put(memory, session) is False  # same chat, same message id
        assert put(memory, session, chat=CHAT_B) is True  # another chat may reuse the id
    with session_scope(sessions) as session:
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 2


def test_messages_without_an_id_are_all_kept(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        assert put(memory, session, message_id=None, text="a") and put(memory, session, message_id=None, text="b")
        assert [m.text for m in memory.recent(session, CHAT_A, 10, 1000)] == ["a", "b"]


def test_recent_returns_the_newest_messages_oldest_first_and_only_of_that_chat(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        for number in range(10):
            put(memory, session, message_id=f"A{number}", text=f"a{number}", timestamp=1000 + number)
        put(memory, session, chat=CHAT_B, message_id="B0", text="secret-b", timestamp=1005)
        recent = memory.recent(session, CHAT_A, 4, 10_000)
        assert [m.text for m in recent] == ["a6", "a7", "a8", "a9"]
        assert all(m.text != "secret-b" for m in memory.recent(session, CHAT_A, 50, 10_000))
        assert [m.text for m in memory.recent(session, CHAT_B, 50, 10_000)] == ["secret-b"]
        assert memory.recent(session, "120363000000000003@g.us", 50, 10_000) == []


def test_recent_respects_the_character_budget_but_always_keeps_the_newest(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        for number in range(5):
            put(memory, session, message_id=f"M{number}", text="x" * 300, timestamp=1000 + number)
        assert len(memory.recent(session, CHAT_A, 50, 700)) == 2
        assert len(memory.recent(session, CHAT_A, 50, 10)) == 1  # at least the newest


def test_text_and_quotes_are_cut_to_a_safe_length(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        put(memory, session, text="y" * 5000, quoted_text="q" * 5000, quoted_message_id="Q")
        row = session.scalars(select(ChatMessage)).one()
        assert len(row.text) == 2000 and len(row.quoted_text) == 500


def test_member_names_are_kept_per_chat_and_updated(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        put(memory, session, sender="ali", sender_name="  Ali   Khan ")
        put(memory, session, message_id="M2", sender="ali", sender_name="Ali K")
        put(memory, session, chat=CHAT_B, sender="ali", sender_name="Alii")
        put(memory, session, message_id="M3", sender="bob", sender_name=None)
        assert memory.name_of(session, CHAT_A, "ali") == "Ali K"
        assert memory.name_of(session, CHAT_B, "ali") == "Alii"
        assert memory.name_of(session, CHAT_A, "bob") is None
        memory.remember_name(session, CHAT_A, "", "x")
        memory.remember_name(session, CHAT_A, "carl", "   ")
        assert session.scalar(select(func.count()).select_from(MemberName)) == 2


def test_ai_messages_do_not_create_names(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        put(memory, session, sender="ak", sender_name="AK", is_ai=True, message_id=None)
        assert memory.name_of(session, CHAT_A, "ak") is None


def test_a_quoted_message_and_a_cached_description_can_be_found(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        put(memory, session, message_id="IMG1", message_type="image", text="[image]", media_size=1234, media_mimetype="image/jpeg")
        memory.set_media_summary(session, CHAT_A, "IMG1", "a red square")
        found = memory.find(session, CHAT_A, "IMG1")
        assert found.media_summary == "a red square" and found.media_size == 1234
        assert memory.find(session, CHAT_B, "IMG1") is None  # another chat cannot see it
        assert memory.find(session, CHAT_A, None) is None and memory.find(session, CHAT_A, "nope") is None


def test_the_latest_recent_media_is_found_only_within_the_time_window(sessions):
    import time

    memory = ConversationMemory()
    now = int(time.time())
    with session_scope(sessions) as session:
        put(memory, session, message_id="OLD", message_type="image", text="[image]", timestamp=now - 1000)
        put(memory, session, message_id="NEW", message_type="audio", text="[voice note]", timestamp=now - 10)
        put(memory, session, message_id="TXT", text="just text", timestamp=now - 5)
        found = memory.latest_media(session, CHAT_A, {"image", "sticker", "audio"}, 300)
        assert found.provider_message_id == "NEW"
        assert memory.latest_media(session, CHAT_A, {"image"}, 300) is None
        assert memory.latest_media(session, CHAT_B, {"image", "audio"}, 300) is None


def test_old_messages_are_forgotten_and_each_chat_keeps_only_its_newest(sessions):
    memory = ConversationMemory(max_per_chat=3, retention_days=7)
    with session_scope(sessions) as session:
        for number in range(6):
            put(memory, session, message_id=f"M{number}", text=f"m{number}", timestamp=1000 + number)
        put(memory, session, chat=CHAT_B, message_id="B1", text="b1")
        put(memory, session, message_id="ANCIENT", text="ancient")
        session.execute(
            update(ChatMessage)
            .where(ChatMessage.provider_message_id == "ANCIENT")
            .values(created_at=datetime.now(UTC) - timedelta(days=8))
        )
    with session_scope(sessions) as session:
        old, extra = memory.purge(session)
    assert old == 1 and extra == 3  # the ancient one, then the three oldest of chat A
    with session_scope(sessions) as session:
        assert [m.text for m in memory.recent(session, CHAT_A, 50, 10_000)] == ["m3", "m4", "m5"]
        assert [m.text for m in memory.recent(session, CHAT_B, 50, 10_000)] == ["b1"]


def test_names_not_seen_for_months_are_forgotten(sessions):
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        memory.remember_name(session, CHAT_A, "old", "Old Name")
        memory.remember_name(session, CHAT_A, "new", "New Name")
        session.execute(
            update(MemberName)
            .where(MemberName.sender_key == "old")
            .values(updated_at=datetime.now(UTC) - timedelta(days=100))
        )
    with session_scope(sessions) as session:
        memory.purge(session)
        assert memory.name_of(session, CHAT_A, "old") is None
        assert memory.name_of(session, CHAT_A, "new") == "New Name"


def test_the_nightly_job_uses_the_configured_limits(sessions, monkeypatch):
    monkeypatch.setattr(scheduler_module, "SessionLocal", sessions)
    monkeypatch.setattr(scheduler_module.settings, "chat_max_stored_per_chat", 2)
    memory = ConversationMemory()
    with session_scope(sessions) as session:
        for number in range(5):
            put(memory, session, message_id=f"M{number}", timestamp=1000 + number)
    scheduler_module.purge_old_messages()
    with session_scope(sessions) as session:
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 2


# ---- many things at once ---------------------------------------------------------------------------
def test_sqlite_uses_delete_journal_mode(sessions):
    with session_scope(sessions) as session:
        assert session.execute(text("PRAGMA journal_mode")).scalar() == "delete"
        assert session.execute(text("PRAGMA busy_timeout")).scalar() == 30000


def test_sixteen_threads_storing_the_same_message_store_it_exactly_once(sessions):
    memory = ConversationMemory()
    results, errors = [], []

    def work():
        try:
            with session_scope(sessions) as session:
                results.append(put(memory, session, message_id="SAME"))
        except Exception as err:  # noqa: BLE001
            errors.append(err)

    threads = [threading.Thread(target=work) for _ in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and results.count(True) == 1 and results.count(False) == 15
    with session_scope(sessions) as session:
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 1


def test_many_threads_storing_different_messages_lose_nothing_and_never_hit_a_lock_error(sessions):
    memory = ConversationMemory()
    errors = []

    def work(worker: int):
        try:
            for number in range(15):
                with session_scope(sessions) as session:
                    put(memory, session, message_id=f"W{worker}-{number}", text=f"{worker}-{number}", sender=f"s{worker}", sender_name=f"Name{worker}")
        except Exception as err:  # noqa: BLE001
            errors.append(err)

    threads = [threading.Thread(target=work, args=(w,)) for w in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    with session_scope(sessions) as session:
        assert session.scalar(select(func.count()).select_from(ChatMessage)) == 8 * 15
        assert session.scalar(select(func.count()).select_from(MemberName)) == 8