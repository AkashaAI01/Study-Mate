import itertools
import tempfile
import uuid
from pathlib import Path

import pymupdf
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.agent.academic_qa import QAService
from backend.agent.chat import ChatService
from backend.agent.llm import LLMResult
from backend.config import Settings
from backend.core.permissions import AdminChecker
from backend.database import init_db, session_scope
from backend.materials.embeddings import HashingEmbedder
from backend.materials.retrieval import VectorStore
from backend.materials.upload import ingest_pdf
from backend.media.vision import VisionService
from backend.services.ai_assistant import AIAssistant
from backend.services.conversation_memory import ConversationMemory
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


class FakeTranscriber:
    """Stands in for the speech-to-text service."""

    def __init__(self, text: str = "hello"):
        self.text = text
        self.error: Exception | None = None
        self.calls: list[tuple[int, str, str]] = []

    def transcribe(self, data: bytes, filename: str = "voice.ogg", mimetype: str = "audio/ogg") -> str:
        self.calls.append((len(data), filename, mimetype))
        if self.error:
            raise self.error
        return self.text


class FakeLLM:
    """A stand-in for the AI model: it returns what the test tells it to and remembers what it was asked."""

    def __init__(self, reply: str = "NOT_FOUND"):
        self.reply = reply
        self.error: Exception | None = None
        self.calls: list[list[dict]] = []
        self.temperatures: list[float | None] = []

    def complete(
        self,
        messages: list[dict],
        max_tokens: int = 1200,
        temperature: float | None = None,
    ) -> LLMResult:
        self.calls.append(messages)
        self.temperatures.append(temperature)
        if self.error:
            raise self.error
        return LLMResult(self.reply, 100, 20)


def make_pdf(path: Path, pages: list[str]) -> Path:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 520, 760), text, fontsize=11)
    document.save(path)
    document.close()
    return path


class Stack:
    """A whole AK backend wired to a FakeAdapter and an in-memory database."""

    _ids = itertools.count(1)

    def __init__(self, bot_is_admin: bool = True, drive=None):
        self.adapter = FakeAdapter(
            bot_ids=[BOT_PN, BOT_LID], groups={GROUP: group_info(bot_is_admin)}
        )
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.settings = Settings(
            agent_name="AK",
            owner_number="+92 300 9999999",
            uploads_dir=str(self.tmp / "uploads"),
            ask_min_score=0.2,
        )
        self.sessions = memory_session_factory()
        self.store = VectorStore.in_memory(f"test_{uuid.uuid4().hex}")
        self.embedder = HashingEmbedder()
        self.llm = FakeLLM()
        self.qa = QAService(self.store, self.embedder, self.llm, "AK", 0.2, 4)
        self.chat_llm = FakeLLM("Hello! How can I help you today?")  # AI Chat's own fake model
        self.vision_llm = FakeLLM("A red square on a white background.")  # a fake vision model
        self.transcriber = FakeTranscriber("Kal class nahi hogi.")
        self.memory = ConversationMemory(200, 7)
        self.admins = AdminChecker(self.adapter)
        self.chat = ChatService(self.chat_llm, "AK", 600, self.settings.owner_call_name)
        self.assistant = AIAssistant(
            chat=self.chat,
            memory=self.memory,
            sessions=self.sessions,
            adapter=self.adapter,
            settings=self.settings,
            admins=self.admins,
            vision=VisionService(self.vision_llm),
            transcriber=self.transcriber,
        )
        self.router = build_router(
            self.adapter,
            self.settings,
            self.sessions,
            self.qa,
            self.assistant,
            drive=drive,
            admins=self.admins,
        )

    def add_material(
        self,
        pages,
        title="Biology 1",
        groups=(GROUP,),
        material_type="handouts",
        book_code="BIO101",
    ):
        """Put a real PDF into the library, exactly as scripts/ingest_pdf.py would."""
        path = make_pdf(self.tmp / f"{uuid.uuid4().hex}.pdf", pages)
        with session_scope(self.sessions) as session:
            result = ingest_pdf(
                source=path,
                title=title,
                subject="BIO",
                material_type=material_type,
                book_code=book_code,
                group_ids=list(groups),
                uploader="owner",
                session=session,
                store=self.store,
                embedder=self.embedder,
                settings=self.settings,
            )
        assert result.ok, result.message
        return result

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