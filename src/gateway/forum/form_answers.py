"""Accumulate answers for multi-field agent forms."""

from __future__ import annotations

from typing import Any

from ..handlers.common import safe_reply_text
from ..logging_setup import get_logger
from ..user_errors import format_user_error

logger = get_logger(__name__)


def _field_key(field: dict[str, Any], index: int) -> str:
    return str(field.get("key") or index)


def _field_title(field: dict[str, Any], index: int) -> str:
    return str(field.get("title") or field.get("key") or f"Вопрос {index + 1}")


async def _edit_field_message(
    bot, chat_id: int, data: dict, index: int, text: str
) -> None:
    message_id = (data.get("messages") or {}).get(str(index))
    if not message_id:
        return
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=int(message_id),
            text=text[:4096],
        )
    except Exception:
        pass


async def _submit_answers(
    *,
    store,
    bot,
    message,
    chat_id: int,
    thread_id: int,
    session_id: str,
    form: dict,
    data: dict,
    orchestrator,
) -> bool:
    fields = form.get("fields") or []
    keys = data.get("keys") or []
    answers = data.get("answers") or {}
    labels = data.get("labels") or {}
    answer = {key: answers[key] for key in keys if key in answers}

    try:
        await orchestrator.reply_form(
            session_id, data.get("form_id"), answer
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "multi_form_submit_failed",
            session_id=session_id,
            form_id=data.get("form_id"),
            error=str(exc),
            exc_info=True,
        )
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return False

    summary = ["✅ *Форма отправлена*"]
    for index, field in enumerate(fields):
        if not isinstance(field, dict):
            continue
        key = _field_key(field, index)
        title = _field_title(field, index)
        if key in answers:
            label = labels.get(key) or answers[key]
            await _edit_field_message(
                bot, chat_id, data, index, f"✅ {title}: {label}"
            )
            summary.append(f"• {title}: {label}")
        else:
            await _edit_field_message(
                bot, chat_id, data, index, f"➖ {title}: пропущено"
            )
            summary.append(f"• {title}: —")

    await safe_reply_text(message, "\n".join(summary))
    await store.clear_state(chat_id, thread_id)
    return True


async def record_answer(
    *,
    store,
    bot,
    message,
    chat_id: int,
    thread_id: int,
    session_id: str,
    state,
    form: dict,
    field_index: int,
    value: Any,
    label: str,
    orchestrator,
) -> bool:
    """Store one field answer and submit when all required fields are set."""
    data = dict(state.data or {})
    fields = form.get("fields") or []
    if field_index < 0 or field_index >= len(fields):
        return False
    field = fields[field_index]
    key = _field_key(field, field_index)
    title = _field_title(field, field_index)

    answers = dict(data.get("answers") or {})
    labels = dict(data.get("labels") or {})
    answers[key] = value
    labels[key] = label
    data["answers"] = answers
    data["labels"] = labels
    data["pending_text"] = None
    await store.set_state(chat_id, thread_id, "form_answers", data)

    await _edit_field_message(
        bot, chat_id, data, field_index, f"✅ {title}: {label}"
    )

    required = data.get("required") or []
    if all(required_key in answers for required_key in required):
        return await _submit_answers(
            store=store,
            bot=bot,
            message=message,
            chat_id=chat_id,
            thread_id=thread_id,
            session_id=session_id,
            form=form,
            data=data,
            orchestrator=orchestrator,
        )
    return True


async def answer_pending_text(
    *,
    message,
    store,
    record,
    state,
    text: str,
    orchestrator,
    bot,
):
    """Finish a custom text answer in a multi-field form."""
    from .router import _text_answer

    data = dict(state.data or {})
    field_index = data.get("pending_text")
    try:
        field_index = int(field_index)
    except (TypeError, ValueError):
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Не удалось определить поле формы.")
        return True

    try:
        forms = await orchestrator.list_forms(record.session_id)
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return True
    form = next(
        (item for item in forms if item.get("id") == data.get("form_id")),
        None,
    )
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
    from ..menu import field_accepts_text

    if not field_accepts_text(field):
        await store.clear_state(message.chat_id, message.message_thread_id)
        await safe_reply_text(message, "❌ Это поле не принимает текст.")
        return True

    try:
        value = _text_answer(field, text)
    except (TypeError, ValueError):
        await safe_reply_text(message, "❌ Введите корректное число.")
        return True

    await record_answer(
        store=store,
        bot=bot,
        message=message,
        chat_id=message.chat_id,
        thread_id=message.message_thread_id,
        session_id=record.session_id,
        state=state,
        form=form,
        field_index=field_index,
        value=value,
        label=text,
        orchestrator=orchestrator,
    )
    return True
