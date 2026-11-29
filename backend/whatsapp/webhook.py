import hmac
import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException

from backend.config import settings
from backend.core.logging import mask_id
from backend.database import SessionLocal
from backend.whatsapp.baileys_adapter import BaileysAdapter
from backend.whatsapp.events import IncomingEvent
from backend.whatsapp.message_router import MessageRouter, build_router

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])


@lru_cache
def get_message_router() -> MessageRouter:
    """One shared router, so rate-limit counters survive between requests.
    Tests replace this with a router that uses the FakeAdapter."""
    adapter = BaileysAdapter(
        base_url=f"http://127.0.0.1:{settings.adapter_port}",
        secret=settings.adapter_shared_secret.get_secret_value(),
    )
    return build_router(adapter, settings, SessionLocal)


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
