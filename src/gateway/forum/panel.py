"""Pinned session panel callbacks (must not edit the pinned message)."""

from __future__ import annotations

import uuid

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from ..bot import get_forum_service, get_orchestrator, get_topic_store
from ..client import OrchestratorAPIError
from ..handlers.common import safe_answer, safe_reply_text
from ..user_errors import format_user_error
from ..menu import CallbackData, create_messages_card, create_session_card
from ..topics.service import PANEL_LEGEND


async def handle_topic_panel(query, context, args: list[str]) -> None:
    action = args[0] if args else ""
    thread_id = getattr(query.message, "message_thread_id", None)
    chat_id = query.message.chat_id
    store = get_topic_store()
    forum = get_forum_service()
    record = await store.get_by_thread(chat_id, thread_id) if store else None
    if not record or not forum:
        await safe_answer(query, "Тема не привязана", show_alert=True)
        return
    session_id = record.session_id
    orchestrator = get_orchestrator()
    try:
        if action == "info":
            session = await orchestrator.get_session(session_id)
            await safe_reply_text(
                query.message, create_session_card(session), parse_mode="Markdown"
            )
        elif action == "messages":
            session = await orchestrator.get_session(session_id)
            messages = await orchestrator.list_messages(session_id, limit=10, refresh=True)
            text = create_messages_card(session, messages, limit=8)
            await safe_reply_text(query.message, text, parse_mode="Markdown")
        elif action == "pause":
            await orchestrator.pause_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(query.message, "⏸ Пауза запрошена.")
        elif action == "resume":
            await orchestrator.resume_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(query.message, "▶️ Возобновлено.")
        elif action == "stop":
            await orchestrator.stop_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(query.message, "🛑 Остановлено.")
        elif action == "complete":
            await orchestrator.complete_session(session_id, str(uuid.uuid4()))
            await safe_reply_text(query.message, "✅ Задача завершена.")
        elif action == "sync":
            result = await orchestrator.sync_session(session_id)
            await safe_reply_text(
                query.message, f"🔄 +{result.messages_added} сообщений."
            )
        elif action == "open":
            result = await orchestrator.open_session_pane(session_id)
            pane_id = result.get("pane_id")
            if store:
                await store.update_pane(session_id, pane_id)
            await safe_edit_text(
                query,
                f"🖥 Панель Herdr открыта: `{pane_id or '—'}`",
            )
        elif action == "transfer":
            machines = [m for m in await orchestrator.list_machines() if m.runtime_configured]
            session = await orchestrator.get_session(session_id)
            targets = [m for m in machines if m.id != session.owner_machine_id]
            if targets:
                await safe_reply_text(
                    query.message,
                    "🔄 Куда перенести?",
                    reply_markup=InlineKeyboardMarkup(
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
                    ),
                )
            else:
                await safe_reply_text(query.message, "❌ Нет другой машины.")
        elif action == "transfer_confirm" and len(args) > 1:
            target = args[1]
            session = await orchestrator.transfer_session(
                session_id,
                target_machine_id=target,
                request_id=str(uuid.uuid4()),
                transfer_runtime=True,
            )
            if store:
                await store.update_pane(session_id, session.herdr_pane_id)
            await safe_reply_text(
                query.message,
                f"✅ Сессия перенесена на `{target}`.\n"
                f"Новый runtime: `{session.runtime_session_id}`",
            )
        elif action == "help":
            await safe_reply_text(
                query.message,
                "❓ *Кнопки панели*\n\n"
                + PANEL_LEGEND
                + "\n\n🔄 Sync — подтянуть новые сообщения из OpenCode.\n"
                "🔄 Перенести — перевезти сессию на другую машину.\n"
                "📋 Инфо — карточка сессии.",
                parse_mode="Markdown",
            )
        elif action == "archive":
            await safe_reply_text(
                query.message,
                "🗄 *В архив?*\n\n"
                f"Сессия `{session_id}` исчезнет из активных, pane закроется, "
                "эта тема будет удалена.\n\n"
                "Сообщения и история сохранятся — сессию можно восстановить "
                "из раздела «История» в /start.",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "🗄 Да, в архив",
                                callback_data=CallbackData.encode(
                                    "tpanel", "archive_confirm"
                                ),
                            )
                        ],
                        [
                            InlineKeyboardButton(
                                "↩️ Отмена",
                                callback_data=CallbackData.encode(
                                    "tpanel", "archive_cancel"
                                ),
                            )
                        ],
                    ]
                ),
                parse_mode="Markdown",
            )
        elif action == "archive_cancel":
            await safe_edit_text(query, "↩️ Отменено. Сессия остаётся активной.")
        elif action == "archive_confirm":
            try:
                await orchestrator.archive_session(session_id)
            except OrchestratorAPIError as exc:
                await safe_reply_text(
                    query.message, f"❌ {format_user_error(exc)}"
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
            await safe_answer(query, "Неизвестное действие", show_alert=True)
            return
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(query.message, f"❌ {format_user_error(exc)}")
    await safe_answer(query)
