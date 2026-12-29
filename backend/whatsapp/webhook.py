import hmac
import logging
import threading
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException

from backend.agent.academic_qa import QAService
from backend.agent.chat import ChatService
from backend.agent.llm import GroqGateway
from backend.config import settings
from backend.core.logging import mask_id
from backend.core.permissions import AdminChecker
from backend.database import SessionLocal
from backend.materials.drive import DriveClient, DriveError, config_problems
from backend.materials.embeddings import get_default_embedder
from backend.materials.retrieval import get_default_store
from backend.media.transcription import GroqTranscriber
from backend.media.vision import VisionService
from backend.services.ai_assistant import AIAssistant
from backend.services.conversation_memory import ConversationMemory
from backend.services.drive_knowledge import DriveKnowledge
from backend.services.drive_library import DriveLibrary
from backend.solver.engine import Solver
from backend.solver.service import SolveService
from backend.whatsapp.baileys_adapter import BaileysAdapter
from backend.whatsapp.events import IncomingEvent
from backend.whatsapp.message_router import MessageRouter, build_router

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])


_router: MessageRouter | None = None
_router_lock = threading.Lock()


def get_message_router() -> MessageRouter:
    """One shared router, so rate-limit counters survive between requests.
    Tests replace this with a router that uses the FakeAdapter.

    The lock matters: several events can arrive at the same moment right after a
    start, and ChromaDB fails if two requests open its folder at the same time."""
    global _router
    with _router_lock:
        if _router is None:
            _router = _create_message_router()
        return _router


def _create_drive_library() -> DriveLibrary | None:
    """The study library, or None (with the reason in the log) if Drive is not set up."""
    problems = config_problems(settings)
    if problems:
        logger.warning("study materials: Google Drive not configured: %s", " ".join(problems))
        return None
    try:
        client = DriveClient.from_settings(settings)
    except DriveError as err:
        logger.warning("study materials: Google Drive unavailable: %s", err)
        return None
    return DriveLibrary(client, Path(settings.uploads_dir), settings.max_send_mb * 1024 * 1024)


def _create_assistant(
    llm: GroqGateway, adapter: BaileysAdapter, admins: AdminChecker
) -> AIAssistant:
    """AK's conversation brain. It reuses the SAME GroqGateway class and API key as !ask:
    the vision model is just a second gateway with another model name."""
    api_key = settings.groq_api_key.get_secret_value()
    chat = ChatService(
        llm=llm,
        agent_name=settings.agent_name,
        max_tokens=settings.chat_max_tokens,
        owner_call_name=settings.owner_call_name,
    )
    vision = None
    if settings.groq_vision_model:
        vision = VisionService(
            GroqGateway(
                api_key=api_key,
                model=settings.groq_vision_model,
                base_url=settings.groq_base_url,
                timeout=settings.llm_timeout_seconds,
            )
        )
    else:
        logger.info("images and stickers: off (GROQ_VISION_MODEL is not set)")
    transcriber = None
    if api_key and settings.groq_stt_model:
        transcriber = GroqTranscriber(
            api_key=api_key,
            model=settings.groq_stt_model,
            base_url=settings.groq_base_url,
            language=settings.stt_language,
        )
    return AIAssistant(
        chat=chat,
        memory=ConversationMemory(
            settings.chat_max_stored_per_chat, settings.chat_retention_days
        ),
        sessions=SessionLocal,
        adapter=adapter,
        settings=settings,
        admins=admins,
        vision=vision,
        transcriber=transcriber,
    )


def _create_message_router() -> MessageRouter:
    adapter = BaileysAdapter(
        base_url=f"http://127.0.0.1:{settings.adapter_port}",
        secret=settings.adapter_shared_secret.get_secret_value(),
    )
    llm = GroqGateway(
        api_key=settings.groq_api_key.get_secret_value(),
        model=settings.groq_model,
        base_url=settings.groq_base_url,
        timeout=settings.llm_timeout_seconds,
    )
    store = get_default_store()
    embedder = get_default_embedder()
    qa = QAService(
        store=store,
        embedder=embedder,
        llm=llm,
        agent_name=settings.agent_name,
        min_score=settings.ask_min_score,
        top_k=settings.ask_top_k,
    )
    admins = AdminChecker(adapter)
    assistant = _create_assistant(llm, adapter, admins)
    drive = _create_drive_library()
    knowledge = None
    if drive is not None:  # !ask reads the same Drive folders as the material commands
        knowledge = DriveKnowledge(
            drive,
            store,
            embedder,
            max_bytes=settings.max_pdf_mb * 1024 * 1024,
            max_pages=settings.max_pdf_pages,
        )
    solve_llm = GroqGateway(
        api_key=settings.groq_api_key.get_secret_value(),
        model=settings.solve_model,
        base_url=settings.groq_base_url,
        timeout=settings.solve_timeout_seconds,
        max_retries=5,
        max_backoff=65,
        reasoning_effort="medium",
    )
    solver = SolveService(
        adapter,
        settings,
        Solver(
            solve_llm,
            settings.agent_name,
            max_tokens=settings.solve_max_tokens,
            tokens_per_minute=settings.solve_tokens_per_minute,
        ),
        qa=qa,
        knowledge=knowledge,
    )
    return build_router(
        adapter,
        settings,
        SessionLocal,
        qa,
        assistant,
        drive=drive,
        knowledge=knowledge,
        admins=admins,
        solver=solver,
    )


def verify_adapter_secret(x_adapter_secret: str | None = Header(default=None)) -> None:
    """Deny by default: only the Node adapter, which knows the shared secret,
    may call the webhook."""
    expected = settings.adapter_shared_secret.get_secret_value()
    if not expected:
        raise HTTPException(status_code=503, detail="Adapter secret is not configured")
    if x_adapter_secret is None or not hmac.compare_digest(
        x_adapter_secret.encode(), expected.encode()
    ):
        raise HTTPException(status_code=401, detail="Invalid adapter secret")


@router.post("/adapter/event", dependencies=[Depends(verify_adapter_secret)])
def receive_adapter_event(
    event: IncomingEvent,
    background: BackgroundTasks,
    message_router: Annotated[MessageRouter, Depends(get_message_router)],
):
    # Log metadata only: never the full message text or the full phone number.
    logger.info(
        "adapter event: type=%s group=%s chat=%s sender=%s has_text=%s participants=%d",
        event.event_type,
        event.is_group,
        mask_id(event.chat_id),
        mask_id(event.sender_id),
        bool(event.text),
        len(event.participants),
    )
    # Answer WhatsApp's adapter immediately; the slow work happens afterwards.
    background.add_task(message_router.handle_event, event)
    return {"status": "received"}