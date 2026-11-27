"""Route plain text messages in forum session topics."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from ..bot import get_config, get_orchestrator, get_topic_store
from ..handlers.common import safe_reply_text
from ..menu import field_accepts_text
from ..user_errors import format_user_error
from .delivery import send_prompt


def _text_answer(field: dict, text: str):
    """Convert a typed message to the value expected by the form field."""
    kind = field.get("type")
    if kind == "multiselect":
        return [text]
    if kind == "integer":
        return int(text)
    if kind == "number":
        return float(text.replace(",", "."))
    return text


async def _handle_form_text(
    message, store, record, state, text: str
) -> bool:
    """Finish a form started with the free-text button."""
    data = dict(state.data or {})
    form_id = data.get("form_id")
    try:
        field_index = int(data.get("field_index"))
    except (TypeError, ValueError):
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Не удалось определить поле формы.")
        return True

    orchestrator = get_orchestrator()
    try:
        forms = await orchestrator.list_forms(record.session_id)
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return True

    form = next((item for item in forms if item.get("id") == form_id), None)
    if not form:
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Форма уже закрыта.")
        return True

    fields = form.get("fields") or []
    if field_index < 0 or field_index >= len(fields):
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Поле формы больше не существует.")
        return True

    field = fields[field_index]
    if not field_accepts_text(field):
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Это поле не принимает текст.")
        return True

    try:
        value = _text_answer(field, text)
    except (TypeError, ValueError):
        await safe_reply_text(message, "❌ Введите корректное число.")
        return True

    key = field.get("key")
    try:
        await orchestrator.reply_form(record.session_id, form_id, {key: value})
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return True

    await store.clear_state(message.chat_id, message.message_thread_id)
    await safe_reply_text(message, f"✅ Ответ отправлен: {text}")
    return True


async def handle_forum_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Send plain text in a session topic to its OpenCode session.

    Returns True when the message was handled by forum routing. General and
    non-forum chats are left to the legacy handlers.
    """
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
            "🪟 Эта тема не привязана к сессии.\\n"
            "Откройте General и создайте сессию через /new, "
            "или отправьте /bind для привязки.",
        )
        return True

    text = (message.text or "").strip()
    if not text:
        return True

    state = await store.get_state(chat.id, thread_id)
    if (
        state
        and state.state == "form_answers"
        and (state.data or {}).get("pending_text") is not None
    ):
        from .form_answers import answer_pending_text

        return await answer_pending_text(
            message=message,
            store=store,
            record=record,
            state=state,
            text=text,
            orchestrator=get_orchestrator(),
            bot=message.get_bot(),
        )
    if state and state.state == "form_text":
        return await _handle_form_text(message, store, record, state, text)

    return await send_prompt(
        message,
        chat_id=chat.id,
        thread_id=thread_id,
        session_id=record.session_id,
        text=text,
    )
