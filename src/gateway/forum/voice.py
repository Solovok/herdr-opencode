"""Voice messages in forum session topics."""

from __future__ import annotations

import time

from telegram import Update
from telegram.ext import ContextTypes

from ..bot import get_config, get_topic_store
from ..client import SttClient
from ..handlers.common import authorized, rate_limited, safe_reply_text
from ..logging_setup import get_logger
from ..user_errors import format_user_error
from .delivery import send_prompt

logger = get_logger(__name__)

VOICE_DISPLAY_PREFIX = "🎤 Расшифровка"
VOICE_PROMPT_PREFIX = "🎤 Голосовое сообщение (расшифровка):"


def _split_transcript(text: str, limit: int = 3900) -> list[str]:
    """Split a long transcript into Telegram-sized messages."""
    chunks: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks or [""]


async def handle_forum_voice(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Transcribe a voice message and send the text to its session."""
    config = get_config()
    if not config.telegram.forum.enabled:
        return
    if not authorized(update):
        return

    chat = update.effective_chat
    message = update.effective_message
    if not chat or not message or chat.id != config.telegram.forum.chat_id:
        return

    thread_id = getattr(message, "message_thread_id", None)
    if not thread_id:
        return

    general = config.telegram.forum.general_thread_id
    if general is not None and thread_id == general:
        await safe_reply_text(
            message, "🎤 Голосовые сообщения доступны в темах сессий."
        )
        return

    if rate_limited(update):
        await safe_reply_text(message, "⏳ Слишком много запросов. Подождите минуту.")
        return

    store = get_topic_store()
    record = await store.get_by_thread(chat.id, thread_id) if store else None
    if not record or record.state != "active":
        await safe_reply_text(
            message,
            "🪟 Эта тема не привязана к сессии.\n"
            "Отправьте /bind, чтобы привязать её к проекту и сессии.",
        )
        return

    if not config.stt.enabled:
        await safe_reply_text(message, "❌ Голосовой ввод отключён в конфиге.")
        return

    voice = getattr(message, "voice", None)
    if voice is None:
        return

    max_bytes = config.stt.max_file_mb * 1024 * 1024
    if voice.file_size and voice.file_size > max_bytes:
        await safe_reply_text(
            message,
            f"❌ Голосовое слишком большое (максимум {config.stt.max_file_mb} МБ).",
        )
        return

    status = None
    try:
        status = await message.reply_text(
            "🎤 Распознаю…", disable_notification=True
        )
    except Exception as exc:  # noqa: BLE001 - status is best effort
        logger.warning("voice_status_failed", error=str(exc))

    try:
        telegram_file = await voice.get_file()
        audio = bytes(await telegram_file.download_as_bytearray())
        try:
            voice_seconds = int(getattr(voice, "duration", 0) or 0)
        except (TypeError, ValueError):
            voice_seconds = 0
        # Local faster-whisper on CPU is roughly real-time or slower.  Do not
        # cut a long voice off at the generic 60s client timeout.
        timeout = min(900, max(config.stt.timeout, voice_seconds * 2 + 30))
        started = time.monotonic()
        client = SttClient(
            config.stt.resolved_service_url,
            language=config.stt.language,
            transcriber=config.stt.transcriber,
            timeout=timeout,
        )
        text = await client.transcribe(audio)
        logger.info(
            "voice_transcribed",
            session_id=record.session_id,
            audio_seconds=voice_seconds,
            timeout=timeout,
            elapsed=round(time.monotonic() - started, 2),
            chars=len(text),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "voice_transcription_failed",
            session_id=record.session_id,
            error=str(exc),
            exc_info=True,
        )
        error_text = f"❌ {format_user_error(exc)}"
        if status is not None:
            try:
                await status.edit_text(error_text)
            except Exception:
                await safe_reply_text(message, error_text)
        else:
            await safe_reply_text(message, error_text)
        return

    chunks = _split_transcript(text)
    total = len(chunks)

    def label(index: int, chunk: str) -> str:
        if total == 1:
            return f"{VOICE_DISPLAY_PREFIX}: {chunk}"
        return f"{VOICE_DISPLAY_PREFIX} ({index}/{total}): {chunk}"

    first = label(1, chunks[0])
    if status is not None:
        try:
            await status.edit_text(first)
        except Exception:
            await safe_reply_text(message, first)
    else:
        await safe_reply_text(message, first)

    for index, chunk in enumerate(chunks[1:], start=2):
        part = label(index, chunk)
        if status is not None:
            try:
                await status.reply_text(part)
                continue
            except Exception:
                pass
        await safe_reply_text(message, part)

    await send_prompt(
        message,
        chat_id=chat.id,
        thread_id=thread_id,
        session_id=record.session_id,
        text=f"{VOICE_PROMPT_PREFIX}\n{text}",
    )
