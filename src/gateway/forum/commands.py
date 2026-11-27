"""Slash commands inside forum session topics."""

from __future__ import annotations

import asyncio
import uuid

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ApplicationHandlerStop, ContextTypes

from ..bot import get_config, get_forum_service, get_orchestrator, get_topic_store
from ..client import OrchestratorAPIError
from ..handlers.common import safe_reply_text
from ..user_errors import format_user_error
from ..menu import CallbackData, create_session_card


TOPIC_COMMANDS = {
    "/start",
    "/help",
    "/status",
    "/info",
    "/pause",
    "/resume",
    "/stop",
    "/complete",
    "/sync",
    "/send",
    "/rename",
    "/transfer",
    "/archive",
    "/open",
    "/bind",
    "/cancel",
}

TOPIC_HELP_SHORT = (
    "🪟 *Сессия*\n\n"
    "Обычный текст — сообщение модели.\n\n"
    "/status /info — карточка сессии\n"
    "/pause /resume — пауза и продолжение\n"
    "/stop — остановить\n"
    "/complete — завершить задачу\n"
    "/archive — в архив и удалить тему\n"
    "/open — открыть pane\n"
    "/sync — синхронизировать\n"
    "/send <текст> — отправить разово\n"
    "/rename <название> — переименовать тему\n"
    "/transfer — на другую машину\n"
    "/cancel — отменить ввод\n"
    "/help full — подробно по командам темы\n\n"
    "Панель управления закреплена в теме."
)

TOPIC_HELP_FULL = (
    "📖 *Команды темы*\n\n"
    "/status или /info — карточка сессии: проект, машина, статус, модель, pane.\n\n"
    "/pause — приостановить сессию.\n"
    "/resume — продолжить после паузы.\n"
    "/stop — остановить работу сессии.\n"
    "/complete — завершить задачу. Сессия и тема остаются.\n\n"
    "/archive — архивировать: убрать из активных, закрыть pane и удалить тему. "
    "История и сообщения сохраняются, восстановление — через «История».\n"
    "/open — открыть pane Herdr для этой сессии.\n\n"
    "/sync — подтянуть новые сообщения, разрешения и вопросы из OpenCode.\n"
    "/send <текст> — отправить одно сообщение, не включая режим чата.\n\n"
    "/rename <название> — переименовать тему.\n"
    "/transfer — перенести сессию на другую машину.\n"
    "/bind — привязать тему к сессии (для непривязанной темы).\n"
    "/cancel — отменить ввод ответа на форму.\n\n"
    "*Кнопки закрепа*\n"
    "⏸ Пауза — приостановить.\n"
    "✅ Завершить — закончить задачу, тема остаётся.\n"
    "🗄 В архив — убрать из активных и удалить тему; история сохраняется.\n"
    "🔄 Sync — синхронизация.\n"
    "🔄 Перенести — на другую машину.\n"
    "📋 Инфо — карточка сессии.\n"
    "❓ Что делают кнопки — эта подсказка."
)


def _command(update: Update) -> str:
    text = (update.effective_message.text or "").strip()
    return text.split(maxsplit=1)[0].split("@", 1)[0].lower()


async def handle_forum_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle commands in forum topics before any legacy General handler.

    General must never leak into a session topic: every command in a topic
    is answered here, then propagation is stopped.
    """
    config = get_config()
    if not config.telegram.forum.enabled:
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
        return

    command = _command(update)
    store = get_topic_store()
    forum = get_forum_service()
    if not store or not forum:
        await safe_reply_text(message, "❌ Forum-транспорт не настроен.")
        raise ApplicationHandlerStop

    record = await store.get_by_thread(chat.id, thread_id)

    if command == "/bind":
        if record and record.state == "active":
            await safe_reply_text(
                message,
                f"✅ Тема уже привязана к сессии `{record.session_id}`.",
            )
        else:
            from .binding import start_binding

            await start_binding(chat.id, thread_id)
        raise ApplicationHandlerStop

    if not record or record.state != "active":
        await safe_reply_text(
            message,
            "🪟 Эта тема не привязана к сессии.\n"
            "Отправьте /bind, чтобы привязать её к проекту и сессии.",
        )
        raise ApplicationHandlerStop

    if command not in TOPIC_COMMANDS:
        await safe_reply_text(
            message,
            "🏠 Эта команда доступна только в General.\n"
            "В теме сессии: /help.",
        )
        raise ApplicationHandlerStop

    session_id = record.session_id
    orchestrator = get_orchestrator()
    state = await store.get_state(chat.id, thread_id)
    form_text = bool(state and state.state == "form_text")
    if form_text and command != "/cancel":
        await store.clear_state(chat.id, thread_id)

    try:
        if command == "/cancel":
            if form_text:
                await store.clear_state(chat.id, thread_id)
                await safe_reply_text(message, "❌ Ввод ответа отменён.")
            else:
                await safe_reply_text(message, "Нечего отменять.")
        elif command in ("/help", "/start"):
            parts = (message.text or "").split(maxsplit=1)
            full = len(parts) > 1 and parts[1].strip().lower() in (
                "full",
                "подробно",
                "полная",
            )
            await safe_reply_text(
                message, TOPIC_HELP_FULL if full else TOPIC_HELP_SHORT
            )
        elif command in ("/status", "/info"):
            session = await orchestrator.get_session(session_id)
            await safe_reply_text(message, create_session_card(session), parse_mode="Markdown")
        elif command == "/pause":
            await orchestrator.pause_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(message, "⏸ Пауза запрошена.")
        elif command == "/resume":
            await orchestrator.resume_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(message, "▶️ Возобновлено.")
        elif command == "/stop":
            await orchestrator.stop_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(message, "🛑 Сессия остановлена.")
        elif command == "/complete":
            await orchestrator.complete_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(message, "✅ Задача завершена.")
        elif command == "/sync":
            result = await orchestrator.sync_session(session_id)
            await safe_reply_text(
                message,
                f"🔄 Синхронизировано: +{result.messages_added} сообщений",
            )
        elif command == "/send":
            parts = (message.text or "").split(maxsplit=1)
            if len(parts) < 2:
                await safe_reply_text(message, "Использование: /send <текст>")
            else:
                try:
                    await orchestrator.send_message(
                        session_id,
                        parts[1],
                        request_id=str(uuid.uuid4()),
                        actor="telegram",
                    )
                except Exception:
                    if forum:
                        await forum.finish_working(session_id)
                    raise
                if forum:
                    try:
                        await forum.mark_delivered(
                            session_id, chat.id, thread_id
                        )
                        asyncio.create_task(
                            forum.mark_working_later(session_id)
                        )
                    except Exception:
                        pass
                await safe_reply_text(message, "✅ Отправлено.")
        elif command == "/rename":
            parts = (message.text or "").split(maxsplit=1)
            if len(parts) < 2:
                await safe_reply_text(message, "Использование: /rename <название темы>")
            else:
                await forum.rename(session_id, parts[1])
                await safe_reply_text(message, "✏️ Тема переименована.")
        elif command == "/transfer":
            machines = [
                m for m in await orchestrator.list_machines() if m.runtime_configured
            ]
            session = await orchestrator.get_session(session_id)
            targets = [m for m in machines if m.id != session.owner_machine_id]
            if not targets:
                await safe_reply_text(message, "❌ Нет другой машины с runtime.")
            else:
                keyboard = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                m.name,
                                callback_data=CallbackData.encode(
                                    "tpanel", "transfer_confirm", m.id
                                ),
                            )
                        ]
                        for m in targets
                    ]
                )
                await safe_reply_text(
                    message, "🔄 Куда перенести сессию?", reply_markup=keyboard
                )
        elif command == "/open":
            result = await orchestrator.open_session_pane(session_id)
            pane_id = result.get("pane_id")
            await store.update_pane(session_id, pane_id)
            await safe_reply_text(
                message,
                f"🖥 Панель Herdr открыта: `{pane_id or '—'}`",
            )
        elif command == "/archive":
            try:
                await orchestrator.archive_session(session_id)
            except OrchestratorAPIError as exc:
                await safe_reply_text(
                    message, f"❌ {format_user_error(exc)}"
                )
                return
            await forum.archive(session_id)
            await forum.bot.send_message(
                chat_id=forum.chat_id,
                text=(
                    f"🗄 Сессия `{session_id}` в архиве. Тема удалена, "
                    "история доступна в «Истории»."
                ),
                parse_mode="Markdown",
            )
        else:
            pass
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
    raise ApplicationHandlerStop
