"""Files sent to a session topic in Telegram."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from ..bot import get_config, get_orchestrator, get_topic_store
from ..handlers.common import safe_reply_text
from ..logging_setup import get_logger
from ..user_errors import format_user_error
from .delivery import send_prompt

logger = get_logger(__name__)

# Bot API refuses getFile above 20 MB, so this is a hard download ceiling.
MAX_FILE_BYTES = 20 * 1024 * 1024


def _file_info(message):
    """Return (telegram file owner, name, size) for a document or largest photo."""
    document = getattr(message, "document", None)
    if document is not None:
        return document, document.file_name or "file", document.file_size or 0
    photos = getattr(message, "photo", None) or []
    if photos:
        photo = photos[-1]
        return photo, f"photo-{photo.file_unique_id}.jpg", photo.file_size or 0
    return None, None, 0


async def handle_forum_file(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """Forward an owner file to the session topic's OpenCode session."""
    config = get_config()
    if not config.telegram.forum.enabled:
        return False
    chat = update.effective_chat
    message = update.effective_message
    if not chat or not message:
        return False
    if chat.id != config.telegram.forum.chat_id:
        return False

    thread_id = getattr(message, "message_thread_id", None)
    if not thread_id:
        return False
    general = config.telegram.forum.general_thread_id
    if general is not None and thread_id == general:
        return False

    store = get_topic_store()
    if not store:
        return False
    record = await store.get_by_thread(chat.id, thread_id)
    if not record or record.state != "active":
        await safe_reply_text(
            message,
            "🪟 Эта тема не привязана к сессии.\n"
            "Откройте General и создайте сессию через /new, "
            "или отправьте /bind для привязки.",
        )
        return True

    get_file, name, declared_size = _file_info(message)
    if get_file is None:
        return False
    if declared_size and declared_size > MAX_FILE_BYTES:
        await safe_reply_text(
            message,
            "❌ Файл больше 20 МБ. Отправьте файл меньшего размера "
            "или положите его в проект и напишите путь.",
        )
        return True

    try:
        telegram_file = await get_file.get_file()
        data = bytes(await telegram_file.download_as_bytearray())
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "file_download_failed", session_id=record.session_id, error=str(exc)
        )
        await safe_reply_text(message, "❌ Не удалось скачать файл из Telegram.")
        return True

    if len(data) > MAX_FILE_BYTES:
        await safe_reply_text(
            message, "❌ Файл больше 20 МБ — Telegram не отдаёт такие файлы боту."
        )
        return True

    orchestrator = get_orchestrator()
    try:
        uploaded = await orchestrator.upload_session_file(
            record.session_id, name, data
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "file_upload_failed",
            session_id=record.session_id,
            name=name,
            error=str(exc),
        )
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return True

    caption = (message.caption or "").strip()
    size_kb = max(1, len(data) // 1024)
    parts = []
    if caption:
        parts.append(caption)
    else:
        parts.append("Пользователь прислал файл.")
    parts.append(f"📎 Файл: `{uploaded['path']}` ({size_kb} КБ)")
    parts.append(
        "Если в подписи указано, куда положить файл, перемести его туда; "
        "иначе читай по этому пути."
    )

    return await send_prompt(
        message,
        chat_id=chat.id,
        thread_id=thread_id,
        session_id=record.session_id,
        text="\n\n".join(parts),
    )
