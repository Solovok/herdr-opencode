"""Command handlers for the Telegram gateway."""

from __future__ import annotations

import json
import uuid
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from ..client import OrchestratorAPIError
from ..logging_setup import get_logger
from ..user_errors import format_user_error
from ..menu import (
    CallbackData,
    MenuBuilder,
    create_messages_card,
    create_session_card,
    create_usage_summary_card,
    create_usage_chart,
    status_icon,
    status_label,
)
from .common import authorized, rate_limited, safe_reply_text, write_audit

logger = get_logger(__name__)

PERIOD_DAYS = {
    "today": 1,
    "сегодня": 1,
    "yesterday": 2,
    "вчера": 2,
    "week": 7,
    "неделя": 7,
    "month": 30,
    "месяц": 30,
}


async def _guard(update: Update) -> bool:
    if not authorized(update):
        await safe_reply_text(update.effective_message, "❌ У вас нет доступа к этому боту.")
        return False
    if rate_limited(update):
        await safe_reply_text(update.effective_message, 
            "⏳ Слишком много запросов. Подождите минуту."
        )
        return False
    return True


def _orchestrator():
    from ..bot import get_orchestrator

    return get_orchestrator()


async def _error(update: Update, exc: Exception, command: str) -> None:
    user = update.effective_user
    text = f"❌ {format_user_error(exc)}"
    status = exc.status_code if isinstance(exc, OrchestratorAPIError) else None
    logger.error("command_failed", command=command, error=str(exc), status_code=status)
    await safe_reply_text(update.effective_message, text)
    if user:
        await write_audit(
            user_id=user.id,
            username=user.username,
            command=command,
            action=command,
            result="error",
            error=str(exc),
        )


async def sessions_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    try:
        sessions = await _orchestrator().list_sessions()
        if not sessions:
            await safe_reply_text(update.message, "⚡ Активных сессий нет")
            return

        builder = MenuBuilder()
        for session in sessions[:10]:
            callback = CallbackData.encode("session", "details", session.id)
            builder.add_button(
                f"{session.project_id} · {session.owner_machine_id}",
                callback,
                status_icon(session.status),
            )
        builder.add_navigation(home="menu:main")
        await safe_reply_text(update.message, 
            f"⚡ *Сессии* ({len(sessions)})\n\nВыберите сессию:",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="sessions",
            action="list",
            result="success",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "sessions")


async def machines_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    try:
        machines = await _orchestrator().list_machines()
        text = "🖥 *Машины*\n\n"
        for machine in machines:
            runtime = "runtime ✓" if machine.runtime_configured else "runtime ✗"
            text += (
                f"{'🟢' if machine.online_status else '🔴'} *{machine.name}* "
                f"(`{machine.id}`)\n{runtime}\n\n"
            )
        await safe_reply_text(update.message, text or "Машин нет", parse_mode="Markdown")
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "machines")


async def usage_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    period = (context.args[0].lower() if context.args else "week")
    days = PERIOD_DAYS.get(period, 7)
    try:
        summary = await _orchestrator().get_usage_summary(days=days)
        text = create_usage_summary_card(summary, period=f"за {days} дн.")
        chart = create_usage_chart(summary, days=min(days, 7))
        if chart:
            text += "\n\n" + chart
        keyboard = (
            MenuBuilder()
            .add_row(
                InlineKeyboardButton(
                    "Сегодня", callback_data=CallbackData.encode("usage", "today")
                ),
                InlineKeyboardButton(
                    "Неделя", callback_data=CallbackData.encode("usage", "week")
                ),
                InlineKeyboardButton(
                    "Месяц", callback_data=CallbackData.encode("usage", "month")
                ),
            )
            .add_navigation(home="menu:main")
            .build()
        )
        await safe_reply_text(update.message, 
            text, reply_markup=keyboard, parse_mode="Markdown"
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="usage",
            action=period,
            result="success",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "usage")


async def budgets_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    try:
        orchestrator = _orchestrator()
        budgets = await orchestrator.list_budgets()
        if not budgets:
            await safe_reply_text(update.message, 
                "🎯 Бюджетов нет. Создать: /newbudget"
            )
            return

        builder = MenuBuilder()
        for budget in budgets[:10]:
            builder.add_button(
                budget.name,
                CallbackData.encode("budget", "details", budget.id),
                "🎯",
            )
        builder.add_navigation(home="menu:main")
        await safe_reply_text(update.message, 
            f"🎯 *Бюджеты* ({len(budgets)})\n\nВыберите бюджет:",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "budgets")


async def show_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if not context.args:
        await safe_reply_text(update.message, "Использование: /show <session_id>")
        return
    session_id = context.args[0]
    try:
        orchestrator = _orchestrator()
        session = await orchestrator.get_session(session_id)
        messages = await orchestrator.list_messages(session_id, limit=10)
        permissions = await orchestrator.list_permissions(session_id, status="pending")
        forms = await orchestrator.list_forms(session_id)

        text = create_session_card(session)
        text += "\n\n" + create_messages_card(session, messages, limit=6)
        if permissions:
            text += "\n\n⏳ *Ожидают разрешения:*\n"
            for permission in permissions:
                text += f"• `{permission.runtime_permission_id}` — {permission.action}\n"
        if forms:
            text += "\n\n❓ *Вопросы агента:*\n"
            for form in forms:
                text += f"• `{form.get('id')}` — {form.get('title') or 'вопрос'}\n"

        builder = _session_actions(session)
        await safe_reply_text(update.message, 
            text[:4000], reply_markup=builder, parse_mode="Markdown"
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "show")


async def send_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if len(context.args) < 2:
        await safe_reply_text(update.message, "Использование: /send <session_id> <текст>")
        return
    session_id = context.args[0]
    text = " ".join(context.args[1:])
    try:
        message = await _orchestrator().send_message(
            session_id, text, request_id=str(uuid.uuid4()), actor="telegram"
        )
        await safe_reply_text(update.message, 
            f"✅ Отправлено в `{session_id}`\nСообщение #{message.id}",
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="send",
            action="send",
            result="success",
            session_id=session_id,
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "send")


async def pause_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _action_command(update, context, "pause")


async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _action_command(update, context, "stop")


async def complete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _action_command(update, context, "complete")


async def _action_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE, action: str
) -> None:
    if not await _guard(update):
        return
    if not context.args:
        await safe_reply_text(update.message, f"Использование: /{action} <session_id>")
        return
    session_id = context.args[0]
    try:
        session = await _orchestrator().get_session(session_id)
        label = {
            "pause": "⏸ Приостановить",
            "stop": "🛑 Остановить",
            "complete": "✅ Завершить",
        }[action]
        keyboard = MenuBuilder().add_button(
            label,
            CallbackData.encode("session", action, session_id),
            "",
        )
        keyboard.add_navigation(back="menu:sessions", home="menu:main")
        await safe_reply_text(update.message, 
            f"Подтвердите действие для `{session_id}`\n"
            f"Проект: {session.project_id}",
            reply_markup=keyboard.build(),
            parse_mode="Markdown",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, action)


async def sync_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if not context.args:
        await safe_reply_text(update.message, "Использование: /sync <session_id>")
        return
    session_id = context.args[0]
    try:
        result = await _orchestrator().sync_session(session_id)
        await safe_reply_text(update.message, 
            f"🔄 Синхронизировано `{session_id}`\n"
            f"Новых сообщений: {result.messages_added}\n"
            f"Разрешений: {result.permissions_pending}\n"
            f"Вопросов: {result.forms_pending}\n"
            f"Статус: {status_label(result.status)}",
            parse_mode="Markdown",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "sync")


async def transfer_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if len(context.args) < 2:
        await safe_reply_text(update.message, 
            "Использование: /transfer <session_id> <target_machine_id>"
        )
        return
    session_id, target = context.args[0], context.args[1]
    try:
        session = await _orchestrator().get_session(session_id)
        keyboard = (
            MenuBuilder()
            .add_button(
                "🔄 Подтвердить перенос",
                CallbackData.encode("session", "transfer_confirm", session_id, target),
                "",
            )
            .add_navigation(back="menu:sessions", home="menu:main")
        )
        await safe_reply_text(update.message, 
            f"Перенести `{session_id}` с *{session.owner_machine_id}* на *{target}*?\n\n"
            "Будет выполнен export/import рантайма и передача lease.",
            reply_markup=keyboard.build(),
            parse_mode="Markdown",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "transfer")


async def approve_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _permission_command(update, context, approved=True)


async def deny_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _permission_command(update, context, approved=False)


async def _permission_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE, approved: bool
) -> None:
    if not await _guard(update):
        return
    if not context.args:
        await safe_reply_text(update.message, 
            f"Использование: /{'approve' if approved else 'deny'} <permission_id>"
        )
        return
    permission_id = context.args[0]
    always = len(context.args) > 1 and context.args[1] in ("always", "всегда")
    try:
        result = await _orchestrator().decide_permission_by_runtime_id(
            permission_id,
            approved=approved,
            always=always,
            request_id=f"perm:{permission_id}:{'y' if approved else 'n'}",
            actor=f"telegram:{update.effective_user.id}",
        )
        await safe_reply_text(update.message, 
            f"{'✅ Разрешено' if approved else '❌ Отклонено'}: `{permission_id}`\n"
            f"Статус: {result.status}",
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="approve" if approved else "deny",
            action="permission",
            result="success",
            error=None,
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "approve" if approved else "deny")


async def answer_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if len(context.args) < 3:
        await safe_reply_text(update.message, 
            "Использование: /answer <session_id> <form_id> <текст|JSON>"
        )
        return
    session_id, form_id = context.args[0], context.args[1]
    raw = " ".join(context.args[2:])

    try:
        forms = await _orchestrator().list_forms(session_id)
        form = next((item for item in forms if item.get("id") == form_id), None)
        if form is None:
            await safe_reply_text(update.message, f"❌ Форма `{form_id}` не найдена", parse_mode="Markdown")
            return

        answer = _build_form_answer(form, raw)
        await _orchestrator().reply_form(session_id, form_id, answer)
        await safe_reply_text(update.message, 
            f"✅ Ответ отправлен в `{session_id}`", parse_mode="Markdown"
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="answer",
            action="form_reply",
            result="success",
            session_id=session_id,
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "answer")


def _build_form_answer(form: dict, raw: str) -> dict:
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fields = form.get("fields") or []
    if len(fields) == 1 and isinstance(fields[0], dict):
        field_id = fields[0].get("key") or fields[0].get("id")
        if field_id:
            return {field_id: raw}
    if not fields:
        return {"value": raw}
    raise ValueError(
        "Форма содержит несколько полей; отправьте JSON-объект field_id -> value"
    )


async def new_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from .wizard import start_new_session

    await start_new_session(update.message, update.effective_user.id)


async def import_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    try:
        items = await _orchestrator().import_panes()
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "import")
        return
    if not items:
        await safe_reply_text(update.message, "🪟 Нет неимпортированных OpenCode panes.")
        return
    from ..bot import get_forum_service, get_topic_store

    forum = get_forum_service()
    store = get_topic_store()
    created = 0
    for item in items:
        if forum and store:
            record = await store.get_by_session(item["id"])
            if not record:
                try:
                    await forum.create(
                        session_id=item["id"],
                        title=f"{item['project_id']} · {item['machine_id']} · {item['id'][-6:]}",
                        project_id=item["project_id"],
                        machine_id=item["machine_id"],
                        pane_id=item.get("herdr_pane_id"),
                        intro_text=(
                            f"Импортирована сессия {item['id']}.\n"
                            f"Проект: {item['project_id']}\n"
                            f"Машина: {item['machine_id']}\n"
                            f"Панель Herdr: {item.get('herdr_pane_id') or '—'}"
                        ),
                    )
                    created += 1
                except Exception as exc:  # noqa: BLE001
                    logger.error("import_topic_create_failed", error=str(exc), session_id=item["id"])
    await safe_reply_text(
        update.message,
        f"✅ Импортировано панелей: {len(items)}\n"
        f"🪟 Создано тем: {created}",
    )
    await write_audit(
        user_id=update.effective_user.id,
        username=update.effective_user.username,
        command="import",
        action="panes",
        result="success",
    )


async def newproject_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from .wizard import start_new_project

    await start_new_project(update.message, update.effective_user.id)


async def setfolder_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    if len(context.args) < 2:
        await safe_reply_text(update.message, "Использование: /setfolder <project_id> <absolute_path>")
        return
    project_id, path = context.args[0], " ".join(context.args[1:])
    if not path.startswith("/"):
        await safe_reply_text(update.message, "❌ Путь должен быть абсолютным.")
        return
    try:
        from ..client.models import ProjectUpdateRequest

        project = await _orchestrator().update_project(
            project_id, ProjectUpdateRequest(working_dir=path.rstrip("/") or "/")
        )
        await safe_reply_text(
            update.message,
            f"✅ Папка проекта `{project.id}`: `{project.working_dir}`",
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            command="setfolder",
            action="update",
            result="success",
        )
    except Exception as exc:  # noqa: BLE001
        await _error(update, exc, "setfolder")


async def newbudget_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from .wizard import start_new_budget

    await start_new_budget(update.message, update.effective_user.id)


async def exit_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    from ..bot import get_db
    from ..state.manager import WizardManager

    await WizardManager(get_db()).clear(update.effective_user.id)
    await safe_reply_text(update.message, "🚪 Вы вышли из режима чата.")


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not authorized(update):
        return
    from ..bot import get_db
    from ..state.manager import WizardManager

    await WizardManager(get_db()).clear(update.effective_user.id)
    await safe_reply_text(update.message, "❌ Диалог отменён")


def _session_actions(session) -> InlineKeyboardMarkup:
    builder = MenuBuilder()
    if session.status.value == "running":
        builder.add_button(
            "Пауза", CallbackData.encode("session", "pause", session.id), "⏸"
        )
    elif session.status.value == "paused":
        builder.add_button(
            "Продолжить", CallbackData.encode("session", "resume", session.id), "▶️"
        )
    if session.status.value not in ("completed", "failed", "cancelled"):
        builder.add_button(
            "Остановить", CallbackData.encode("session", "stop", session.id), "🛑"
        )
        builder.add_button(
            "Завершить", CallbackData.encode("session", "complete", session.id), "✅"
        )
        builder.add_row(
            InlineKeyboardButton(
                "💬 Сообщения", callback_data=CallbackData.encode("session", "messages", session.id)
            ),
            InlineKeyboardButton(
                "🔄 Синхронизация", callback_data=CallbackData.encode("session", "sync", session.id)
            ),
        )
    builder.add_navigation(back="menu:sessions", home="menu:main")
    return builder.build()
