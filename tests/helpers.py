import itertools

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import Settings
from backend.database import init_db
from backend.whatsapp.events import IncomingEvent
from backend.whatsapp.fake_adapter import FakeAdapter
from backend.whatsapp.message_router import build_router

GROUP = "120363000000000000@g.us"
BOT_PN = "923496447225@s.whatsapp.net"
BOT_LID = "777888999@lid"
OWNER_PN = "923009999999@s.whatsapp.net"
OWNER_LID = "333444555@lid"
ADMIN_PN = "923007777777@s.whatsapp.net"
ADMIN_LID = "555666777@lid"
STUDENT_PN = "923001234567@s.whatsapp.net"
STUDENT_LID = "111222333444555@lid"
STUDENT2_PN = "923002222222@s.whatsapp.net"
STUDENT2_LID = "999000111222@lid"


def group_info(bot_is_admin: bool = True) -> dict:
    return {
        "chat_id": GROUP,
        "subject": "Test group",
        "bot_is_admin": bot_is_admin,
        "participants": [
            {"id": BOT_LID, "lid": BOT_LID, "phone_number": BOT_PN, "admin": "admin"},
            {
                "id": ADMIN_LID,
                "lid": ADMIN_LID,
                "phone_number": ADMIN_PN,
                "admin": "admin",
            },
            {
                "id": STUDENT_LID,
                "lid": STUDENT_LID,
                "phone_number": STUDENT_PN,
                "admin": None,
            },
            {
                "id": STUDENT2_LID,
                "lid": STUDENT2_LID,
                "phone_number": STUDENT2_PN,
                "admin": None,
            },
            {
                "id": OWNER_LID,
                "lid": OWNER_LID,
                "phone_number": OWNER_PN,
                "admin": None,
            },
        ],
    }


def memory_session_factory() -> sessionmaker:
    """A throw-away database that lives only in memory."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_db(engine)
    return sessionmaker(engine, expire_on_commit=False)


class Stack:
    """A whole AK backend wired to a FakeAdapter and an in-memory database."""

    _ids = itertools.count(1)

    def __init__(self, bot_is_admin: bool = True):
        self.adapter = FakeAdapter(
            bot_ids=[BOT_PN, BOT_LID], groups={GROUP: group_info(bot_is_admin)}
        )
        self.settings = Settings(agent_name="AK", owner_number="+92 300 9999999")
        self.sessions = memory_session_factory()
        self.router = build_router(self.adapter, self.settings, self.sessions)

    def event(self, text: str | None, **overrides) -> IncomingEvent:
        data = {
            "event_type": "message",
            "chat_id": GROUP,
            "is_group": True,
            "provider_message_id": f"MSG{next(self._ids)}",
            "sender_id": STUDENT_PN,
            "sender_alt_id": STUDENT_LID,
            "raw_participant": STUDENT_LID,
            "text": text,
        }
        data.update(overrides)
        return IncomingEvent(**data)

    def send(self, text: str | None = "", **overrides) -> None:
        self.router.handle_event(self.event(text, **overrides))

    def as_admin(self, text: str | None = "", **overrides) -> None:
        self.send(
            text,
            sender_id=ADMIN_PN,
            sender_alt_id=ADMIN_LID,
            raw_participant=ADMIN_LID,
            **overrides,
        )

    def as_owner(self, text: str | None = "", **overrides) -> None:
        self.send(
            text,
            sender_id=OWNER_PN,
            sender_alt_id=None,
            raw_participant=None,
            **overrides,
        )

    def sticker(self, **overrides) -> None:
        self.send(None, message_type="sticker", **overrides)

    @property
    def replies(self) -> list[str]:
        return [text for _, text in self.adapter.sent]
