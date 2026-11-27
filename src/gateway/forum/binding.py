"""Wizard for binding a manually created Telegram topic to a session."""

from __future__ import annotations

import uuid
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from ..bot import get_config, get_forum_service, get_orchestrator, get_topic_store
from ..client.models import CreateSessionRequest
from ..handlers.common import safe_edit_text, safe_reply_text
from ..menu import CallbackData, status_label

DEFAULT_PROVIDER = "opencode-go"
DEFAULT_MODEL = "deepseek-v4.1-flash"


def _buttons(rows):
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(text, callback_data=data) for text, data in row] for row in rows]
    )


async def _projects(chat_id: int, thread_id: int):
    orchestrator = get_orchestrator()
    projects = await orchestrator.list_projects()
    rows = [
        [(p.name, CallbackData.encode("tbind", "project", p.id))]
        for p in projects[:10]
    ]
    if not rows:
        await get_forum_service().bot.send_message(
            chat_id=chat_id,
            message_thread_id=thread_id,
            text="Нет проектов. Создайте проект в General: /newproject",
        )
        return
    await get_forum_service().bot.send_message(
        chat_id=chat_id,
        message_thread_id=thread_id,
        text="🪟 Тема не привязана. Шаг 1/3: выберите проект.",
        reply_markup=_buttons(rows),
    )


async def start_binding(chat_id: int, thread_id: int) -> None:
    store = get_topic_store()
    if store:
        await store.set_state(chat_id, thread_id, "tbind:project", {})
    await _projects(chat_id, thread_id)


async def handle_topic_created(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """React to a user-created forum topic; ignore bot-created topics."""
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
    forum = get_forum_service()
    if forum and forum.is_pending(thread_id):
        return
    store = get_topic_store()
    if store and await store.get_by_thread(chat.id, thread_id):
        return
    await start_binding(chat.id, thread_id)


async def handle_topic_bind_callback(
    query, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    """Handle tbind:* buttons inside a user-created topic."""
    if not args:
        await safe_edit_text(query, "❌ Некорректная привязка.")
        return
    chat_id = query.message.chat_id
    thread_id = getattr(query.message, "message_thread_id", None)
    if not thread_id:
        await safe_edit_text(query, "❌ Это не forum topic.")
        return
    action = args[0]
    orchestrator = get_orchestrator()

    if action == "project" and len(args) > 1:
        project = await orchestrator.get_project(args[1])
        machines = [
            m for m in await orchestrator.list_machines() if m.runtime_configured
        ]
        rows = [
            [(m.name, CallbackData.encode("tbind", "machine", project.id, m.id))]
            for m in machines[:8]
        ]
        await safe_edit_text(
            query,
            f"Шаг 2/3: выберите машину для проекта {project.name}.",
            reply_markup=_buttons(rows),
        )
        return

    if action == "machine" and len(args) > 2:
        project_id, machine_id = args[1], args[2]
        sessions = await orchestrator.list_sessions(project_id=project_id)
        rows = [
            [
                (
                    f"↩️ {status_label(s.status)} · {s.owner_machine_id} · {s.id[-6:]}",
                    CallbackData.encode("tbind", "restore", project_id, machine_id, s.id),
                )
            ]
            for s in sessions[:8]
        ]
        rows.append(
            [
                (
                    "➕ Новая сессия",
                    CallbackData.encode("tbind", "new", project_id, machine_id),
                )
            ]
        )
        await safe_edit_text(
            query,
            "Шаг 3/3: выберите существующую сессию или создайте новую.",
            reply_markup=_buttons(rows),
        )
        return

    if action == "new" and len(args) > 2:
        project_id, machine_id = args[1], args[2]
        project = await orchestrator.get_project(project_id)
        try:
            models = await orchestrator.get_machine_models(machine_id)
        except Exception:
            models = []
        chosen = next(
            (
                m
                for m in models
                if m.get("provider_id") == DEFAULT_PROVIDER
                and m.get("id") == DEFAULT_MODEL
            ),
            None,
        )
        if not chosen and models:
            chosen = models[0]
        if not chosen:
            await safe_edit_text(query, "❌ На машине нет моделей.")
            return
        session_id = f"sess-{uuid.uuid4().hex[:12]}"
        session = await orchestrator.create_session(
            CreateSessionRequest(
                id=session_id,
                project_id=project_id,
                owner_machine_id=machine_id,
                runtime_type="opencode",
                provider_id=chosen.get("provider_id"),
                model_id=chosen.get("id"),
                working_dir=project.working_dir,
                start_runtime=True,
                initial_prompt=None,
            )
        )
        forum = get_forum_service()
        await forum.bind_existing(
            thread_id=thread_id,
            session_id=session_id,
            title=project.name,
            project_id=project_id,
            machine_id=machine_id,
            pane_id=session.herdr_pane_id,
            intro_text=(
                f"Сессия {session_id} создана.\\n"
                f"Проект: {project.name}\\n"
                f"Машина: {machine_id}\\n"
                f"Модель: {chosen.get('id')}\\n\\n"
                "Обычный текст уходит в модель."
            ),
        )
        await safe_edit_text(
            query,
            f"✅ Тема привязана к новой сессии `{session_id}`.",
        )
        return

    if action == "restore" and len(args) > 3:
        project_id, machine_id, session_id = args[1], args[2], args[3]
        session = await orchestrator.activate_session(
            session_id, target_machine_id=machine_id, request_id=str(uuid.uuid4())
        )
        project = await orchestrator.get_project(project_id)
        forum = get_forum_service()
        await forum.bind_existing(
            thread_id=thread_id,
            session_id=session_id,
            title=project.name,
            project_id=project_id,
            machine_id=machine_id,
            pane_id=session.herdr_pane_id,
            intro_text=f"Сессия {session_id} восстановлена из истории.",
        )
        await safe_edit_text(
            query,
            f"✅ Тема привязана к сессии `{session_id}`.",
        )
        return

    await safe_edit_text(query, "❌ Неизвестный шаг привязки.")
