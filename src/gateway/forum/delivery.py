"""Shared delivery path for prompts originating in a session topic."""

from __future__ import annotations

import asyncio
import uuid

from ..bot import get_forum_service, get_orchestrator
from ..handlers.common import safe_reply_text
from ..logging_setup import get_logger
from ..user_errors import format_user_error

logger = get_logger(__name__)


async def send_prompt(
    message,
    *,
    chat_id: int,
    thread_id: int,
    session_id: str,
    text: str,
) -> bool:
    """Send text to the session and manage the delivery/working status."""
    forum = get_forum_service()
    try:
        await get_orchestrator().send_message(
            session_id,
            text,
            request_id=str(uuid.uuid4()),
            actor="telegram",
        )
    except Exception as exc:  # noqa: BLE001
        if forum:
            await forum.finish_working(session_id)
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return True

    if forum:
        try:
            await forum.mark_delivered(session_id, chat_id, thread_id)
            asyncio.create_task(forum.mark_working_later(session_id))
        except Exception as exc:  # noqa: BLE001 - status is best effort
            logger.warning(
                "delivery_status_failed",
                session_id=session_id,
                error=str(exc),
            )
    return True
