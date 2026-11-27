"""Callback query router and handlers."""

import json
import uuid
from datetime import datetime
from urllib.parse import quote, unquote

from telegram import InlineKeyboardButton, Update
from telegram.ext import ContextTypes

from ..logging_setup import get_logger
from ..bot import get_orchestrator, get_config, get_topic_store
from ..menu import (
    MenuBuilder,
    CallbackData,
    create_system_status_card,
    create_machine_card,
    create_session_card,
    create_budget_card,
    create_usage_summary_card,
    create_messages_card,
    create_permission_card,
    status_label,
)
from ..client import OrchestratorAPIError
from ..user_errors import format_user_error
from ..forum.binding import handle_topic_bind_callback
from ..forum.form_answers import record_answer
from ..forum.panel import handle_topic_panel
from .common import (
    authorized,
    rate_limited,
    safe_answer,
    safe_edit_text,
    safe_reply_text,
    write_audit,
)

logger = get_logger(__name__)

# Callbacks that are safe inside a session topic.  Everything else belongs to
# General; Telegram must never render the General menu in a topic.
TOPIC_CALLBACK_ACTIONS = {"tpanel", "tbind", "form", "perm", "noop"}


def _topic_thread_id(update: Update) -> int | None:
    """Return the session-topic thread id, or None outside session topics."""
    config = get_config()
    if not config.telegram.forum.enabled:
        return None
    chat = update.effective_chat
    if not chat or chat.id != config.telegram.forum.chat_id:
        return None
    message = getattr(update, "callback_query", None)
    message = getattr(message, "message", None) if message else None
    thread_id = getattr(message, "message_thread_id", None)
    if not thread_id:
        return None
    general = config.telegram.forum.general_thread_id
    if general is not None and thread_id == general:
        return None
    return thread_id


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route callback queries to appropriate handlers.

    Args:
        update: Telegram update
        context: Bot context
    """
    query = update.callback_query

    user_id = update.effective_user.id
    callback_data = query.data

    logger.info("callback_query", user_id=user_id, callback_data=callback_data)
    await safe_answer(query)

    if not authorized(update):
        logger.warning("unauthorized_callback", user_id=user_id)
        await safe_edit_text(query, "❌ У вас нет доступа к этому боту.")
        return

    if rate_limited(update):
        await safe_edit_text(query, "⏳ Слишком много запросов. Подождите минуту.")
        return

    # Parse callback data
    action, args = CallbackData.decode(callback_data)

    if _topic_thread_id(update) is not None and action not in TOPIC_CALLBACK_ACTIONS:
        logger.info(
            "callback_blocked_in_topic",
            user_id=user_id,
            callback_data=callback_data,
        )
        await safe_answer(
            query, "Это действие доступно только в General.", show_alert=True
        )
        return

    # Route to handlers
    handlers = {
        "menu": handle_menu_navigation,
        "session": handle_session_action,
        "project": handle_project_action,
        "machine": handle_machine_action,
        "budget": handle_budget_action,
        "usage": handle_usage_action,
        "settings": handle_settings_action,
        "perm": handle_permission_callback,
        "new": handle_new_callback,
        "chat": handle_chat_action,
        "form": handle_form_callback,
        "tbind": handle_topic_bind_callback,
        "tpanel": handle_topic_panel,
        "herdr": handle_herdr_action,
        "art": handle_artifact_action,
        "noop": handle_noop,
    }

    handler = handlers.get(action)
    callback_session_id = args[1] if action == "session" and len(args) > 1 else None
    if handler:
        try:
            await handler(query, context, args)
            if action != "noop":
                await write_audit(
                    user_id=user_id,
                    username=query.from_user.username,
                    command=f"callback:{action}",
                    action=args[0] if args else action,
                    result="success",
                    session_id=callback_session_id,
                )
        except OrchestratorAPIError as e:
            logger.error("callback_handler_api_error", error=str(e), status_code=e.status_code)
            await write_audit(
                user_id=user_id,
                username=query.from_user.username,
                command=f"callback:{action}",
                action=args[0] if args else action,
                result="error",
                session_id=callback_session_id,
                error=str(e),
            )
            await safe_edit_text(query, f"❌ {format_user_error(e)}")
        except Exception as e:
            logger.error("callback_handler_error", error=str(e), exc_info=True)
            await write_audit(
                user_id=user_id,
                username=query.from_user.username,
                command=f"callback:{action}",
                action=args[0] if args else action,
                result="error",
                session_id=callback_session_id,
                error=str(e),
            )
            await safe_edit_text(query, f"❌ {format_user_error(e)}")
    else:
        logger.warning("unknown_callback_action", action=action)
        await safe_edit_text(query, f"❌ Неизвестное действие: {action}")


async def handle_noop(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle no-op callback (for non-clickable buttons).

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments
    """
    # Just acknowledge, don't edit message
    pass


async def handle_menu_navigation(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle menu navigation.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (menu_id)
    """
    if not args:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    menu_id = args[0]
    orchestrator = get_orchestrator()

    if menu_id == "main":
        # Main menu
        text = (
            "🤖 *Herdr Control*\n\n"
            "Удалённое управление AI coding сессиями\n\n"
            "Выберите раздел:"
        )
        keyboard = MenuBuilder.create_main_menu()

        await safe_edit_text(query, 
            text,
            reply_markup=keyboard,
            parse_mode="Markdown",
        )

    elif menu_id == "system_status":
        # System status
        machines = await orchestrator.list_machines()
        sessions = await orchestrator.list_sessions()

        text = create_system_status_card(machines, sessions)
        keyboard = MenuBuilder().add_navigation(home="menu:main").build()

        await safe_edit_text(query, 
            text,
            reply_markup=keyboard,
            parse_mode="Markdown",
        )

    elif menu_id == "machines":
        # Machines list
        machines = await orchestrator.list_machines()

        builder = MenuBuilder()
        for machine in machines:
            status_icon = "🟢" if machine.online_status else "🔴"
            callback = CallbackData.encode("machine", "details", machine.id)
            builder.add_button(f"{machine.name}", callback, status_icon)

        builder.add_navigation(home="menu:main")

        text = (
            "🖥 *Машины*\n\n"
            f"Всего: {len(machines)}\n"
            f"Онлайн: {sum(1 for m in machines if m.online_status)}\n\n"
            "Выберите машину:"
        )

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif menu_id == "history":
        sessions = await orchestrator.list_sessions(include_archived=True)
        archived = [s for s in sessions if getattr(s, "archived_at", None)]
        if not archived:
            await safe_edit_text(
                query,
                "📚 История пуста.",
                reply_markup=MenuBuilder()
                .add_navigation(back="menu:main", home="menu:main")
                .build(),
            )
            return
        builder = MenuBuilder()
        for session in archived[:8]:
            builder.add_button(
                f"{session.project_id[:20]} · {session.id[-6:]}",
                CallbackData.encode("session", "details", session.id),
                "📚",
            )
        builder.add_navigation(back="menu:main", home="menu:main")
        await safe_edit_text(
            query,
            f"📚 *История сессий* ({len(archived)})\n\nВыберите сессию для восстановления:",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif menu_id == "sessions":
        page = int(args[1]) if len(args) > 1 and args[1].isdigit() else 0
        page_size = 8
        sessions = await orchestrator.list_sessions()
        total_pages = max(1, (len(sessions) + page_size - 1) // page_size)
        page = min(max(page, 0), total_pages - 1)
        slice_start = page * page_size
        page_sessions = sessions[slice_start : slice_start + page_size]

        from ..menu import status_icon

        builder = MenuBuilder()
        for session in page_sessions:
            project_short = (
                session.project_id[:28] + "..."
                if len(session.project_id) > 28
                else session.project_id
            )
            builder.add_button(
                project_short,
                CallbackData.encode("session", "details", session.id),
                status_icon(session.status),
            )

        builder.add_button("Новая сессия", "new:start", "➕")
        builder.add_pagination(
            prev_callback=(
                CallbackData.encode("menu", "sessions", str(page - 1))
                if page > 0
                else None
            ),
            next_callback=(
                CallbackData.encode("menu", "sessions", str(page + 1))
                if page + 1 < total_pages
                else None
            ),
            page_info=f"{page + 1}/{total_pages}",
        )
        builder.add_navigation(home="menu:main")

        text = (
            "⚡ *Сессии*\n\n"
            f"Всего: {len(sessions)} · страница {page + 1}/{total_pages}\n\n"
            "Выберите сессию:"
        )
        await safe_edit_text(query, text, reply_markup=builder.build())

    elif menu_id == "usage":
        # Usage summary
        summary = await orchestrator.get_usage_summary(days=1)
        text = create_usage_summary_card(summary, period="сегодня")

        from ..menu import MenuItem

        builder = (
            MenuBuilder()
            .add_row(
                MenuItem("Вчера", CallbackData.encode("usage", "yesterday"), "📅"),
                MenuItem("Неделя", CallbackData.encode("usage", "week"), "📅"),
                MenuItem("Месяц", CallbackData.encode("usage", "month"), "📅"),
            )
            .add_navigation(home="menu:main")
        )

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif menu_id == "budgets":
        page = int(args[1]) if len(args) > 1 and args[1].isdigit() else 0
        page_size = 8
        budgets = await orchestrator.list_budgets()
        total_pages = max(1, (len(budgets) + page_size - 1) // page_size)
        page = min(max(page, 0), total_pages - 1)
        page_budgets = budgets[page * page_size : (page + 1) * page_size]

        builder = MenuBuilder()
        for budget in page_budgets:
            try:
                status = await orchestrator.get_budget_status(budget.id)
                percent = status.percent_used
            except OrchestratorAPIError:
                percent = 0
            if percent >= budget.hard_threshold_percent:
                icon = "🔴"
            elif percent >= budget.soft_threshold_percent:
                icon = "⚠️"
            else:
                icon = "✅"
            builder.add_button(
                f"{budget.name} · {percent}%",
                CallbackData.encode("budget", "details", budget.id),
                icon,
            )

        builder.add_button("Новый бюджет", "new:budget_start", "➕")
        builder.add_pagination(
            prev_callback=(
                CallbackData.encode("menu", "budgets", str(page - 1))
                if page > 0
                else None
            ),
            next_callback=(
                CallbackData.encode("menu", "budgets", str(page + 1))
                if page + 1 < total_pages
                else None
            ),
            page_info=f"{page + 1}/{total_pages}",
        )
        builder.add_navigation(home="menu:main")

        await safe_edit_text(
            query,
            f"🎯 *Бюджеты*\n\nВсего: {len(budgets)} · страница {page + 1}/{total_pages}\n\nВыберите бюджет:",
            reply_markup=builder.build(),
        )

    elif menu_id == "artifacts":
        await _show_artifacts(query, config=get_config())

    elif menu_id == "settings":
        # Settings menu
        from ..bot import get_db
        from ..db.models import NotificationSubscription
        from sqlalchemy import select

        config = get_config()
        db = get_db()
        chat_id = query.message.chat_id

        # Get current subscriptions
        async with db.get_session() as session:
            result = await session.execute(
                select(NotificationSubscription).where(NotificationSubscription.chat_id == chat_id)
            )
            subscriptions = result.scalars().all()
        sub_dict = {sub.notification_type: sub.enabled for sub in subscriptions}

        # Notification types
        notification_types = {
            "budget_alert": "🔔 Превышение бюджета",
            "quota_exhausted": "⚠️ Исчерпана квота",
            "session_waiting": "⏳ Сессия ждёт действия",
            "session_completed": "✅ Сессия завершена",
            "session_failed": "❌ Сессия упала",
            "session_transferred": "🔄 Сессия передана",
        }

        text = "⚙️ **Настройки**\n\n"
        text += f"**Уведомления:** {'✅ Включены' if config.notifications.enabled else '❌ Отключены'}\n"
        text += f"**Часовой пояс:** {config.ui.timezone}\n"
        text += f"**Язык:** {config.ui.language}\n"
        auto = "✅ Включено" if config.history.auto_restore else "❌ Отключено"
        text += f"**Автовосстановление истории:** {auto}\n\n"

        text += "**Подписки на уведомления:**\n"
        for ntype, label in notification_types.items():
            status = "✅" if sub_dict.get(ntype, True) else "❌"
            text += f"  {status} {label}\n"

        builder = MenuBuilder()
        builder.add_button("🔔 Управление подписками", CallbackData.encode("settings", "subscriptions"), "")
        builder.add_button("🕐 Часовой пояс", CallbackData.encode("settings", "timezone"), "")
        builder.add_button("🌍 Язык", CallbackData.encode("settings", "language"), "")
        builder.add_navigation(back="menu:main", home="menu:main")

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    else:
        await safe_edit_text(query, f"❌ Неизвестное меню: {menu_id}")


async def handle_project_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Browse projects and their sessions."""
    action = args[0] if args else "list"
    orchestrator = get_orchestrator()

    if action == "list":
        projects = await orchestrator.list_projects()
        if not projects:
            await safe_edit_text(query, "📁 Проектов пока нет. Создайте: /newproject")
            return
        builder = MenuBuilder()
        for project in projects[:8]:
            builder.add_button(
                f"{project.name} · {project.working_dir or '—'}"[:55],
                CallbackData.encode("project", "details", project.id),
                "📁",
            )
        builder.add_button("➕ Новый проект", "new:project_new", "")
        builder.add_navigation(back="menu:main", home="menu:main")
        await safe_edit_text(
            query,
            "📁 *Проекты*\n\nВыберите проект:",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
        return

    if action == "details":
        project_id = args[1]
        project = await orchestrator.get_project(project_id)
        sessions = await orchestrator.list_sessions(project_id=project_id)
        text = (
            f"📁 *{project.name}*\n"
            f"ID: `{project.id}`\n"
            f"Папка: `{project.working_dir or '—'}`\n"
            f"Repo: `{project.repo_url}`\n\n"
            f"Сессий: {len(sessions)}"
        )
        builder = MenuBuilder()
        for session in sessions[:8]:
            builder.add_button(
                f"{status_label(session.status)} · {session.owner_machine_id} · {session.id[-6:]}",
                CallbackData.encode("session", "details", session.id),
                "⚡",
            )
        builder.add_button("➕ Новая сессия", "new:start", "")
        builder.add_navigation(back="project:list", home="menu:main")
        await safe_edit_text(query, text, reply_markup=builder.build(), parse_mode="Markdown")
        return

    await safe_edit_text(query, "❌ Неизвестное действие проекта.")


async def handle_herdr_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Browse live Herdr panes on machines with the helper configured."""
    action = args[0] if args else "machines"
    orchestrator = get_orchestrator()

    if action == "machines":
        machines = [
            m for m in await orchestrator.list_machines() if m.helper_configured
        ]
        if not machines:
            await safe_edit_text(
                query,
                "❌ Herdr helper не настроен ни на одной машине.\n"
                "См. doc/HERDR_HELPER.md.",
            )
            return
        builder = MenuBuilder()
        for machine in machines:
            builder.add_button(
                machine.name,
                CallbackData.encode("herdr", "panes", machine.id),
                "🖥",
            )
        builder.add_navigation(back="menu:main", home="menu:main")
        await safe_edit_text(
            query,
            "🖥 *Herdr panes*\n\nВыберите машину:",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
        return

    if action == "panes":
        machine_id = args[1]
        try:
            payload = await orchestrator.list_herdr_panes(machine_id)
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
            return
        panes = payload.get("panes") or []
        if not panes:
            await safe_edit_text(query, "🖥 В Herdr нет открытых panes.")
            return
        builder = MenuBuilder()
        for pane in panes[:8]:
            pane_id = quote(str(pane.get("pane_id")), safe="")
            icon = "🟢" if pane.get("agent_status") in ("idle", "done") else "🟡"
            label = f"{icon} {pane.get('workspace_label') or ''} · {pane.get('title') or pane.get('pane_id')}"
            builder.add_button(
                label[:55],
                CallbackData.encode("herdr", "pane", machine_id, pane_id),
                "",
            )
        builder.add_navigation(back="herdr:machines", home="menu:main")
        await safe_edit_text(
            query,
            f"🖥 *Herdr panes · {machine_id}*\n\n"
            f"Всего: {len(panes)}",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
        return

    if action == "pane":
        machine_id = args[1]
        pane_id = unquote(args[2])
        payload = await orchestrator.list_herdr_panes(machine_id)
        pane = next(
            (p for p in payload.get("panes", []) if p.get("pane_id") == pane_id),
            None,
        )
        if not pane:
            await safe_edit_text(
                query,
                "❌ Панель Herdr больше не существует. Откройте сессию "
                "заново командой /open.",
            )
            return
        builder = MenuBuilder()
        encoded = quote(pane_id, safe="")
        builder.add_row(
            InlineKeyboardButton(
                "🔄 Обновить",
                callback_data=CallbackData.encode("herdr", "output", machine_id, encoded),
            ),
            InlineKeyboardButton(
                "✍️ Написать",
                callback_data=CallbackData.encode("herdr", "send", machine_id, encoded),
            ),
        )
        builder.add_navigation(back=CallbackData.encode("herdr", "panes", machine_id), home="menu:main")
        await safe_edit_text(
            query,
            f"🖥 *Herdr pane* `{pane_id}`\n\n"
            f"Машина: `{machine_id}`\n"
            f"Workspace: {pane.get('workspace_label')}\n"
            f"Title: {pane.get('title')}\n"
            f"Cwd: `{pane.get('cwd')}`\n"
            f"Agent: {pane.get('agent') or '—'} · {pane.get('agent_status')}",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )
        return

    if action == "output":
        machine_id = args[1]
        pane_id = unquote(args[2])
        try:
            result = await orchestrator.read_herdr_pane(machine_id, pane_id, lines=120)
            output = (result.get("output") or "").strip()
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
            return
        builder = MenuBuilder()
        builder.add_button(
            "🔄 Обновить",
            CallbackData.encode("herdr", "output", machine_id, quote(pane_id, safe="")),
            "",
        )
        builder.add_navigation(
            back=CallbackData.encode("herdr", "pane", machine_id, quote(pane_id, safe="")),
            home="menu:main",
        )
        text = f"🖥 *{pane_id}*\n\n`{(output or '—')[-3500:]}`"
        await safe_edit_text(query, text, reply_markup=builder.build(), parse_mode="Markdown")
        return

    if action == "send":
        machine_id = args[1]
        pane_id = unquote(args[2])
        from ..bot import get_db
        from ..state.manager import WizardManager

        await WizardManager(get_db()).set(
            query.from_user.id,
            "pane_reply",
            {"machine_id": machine_id, "pane_id": pane_id},
        )
        builder = MenuBuilder()
        builder.add_navigation(
            back=CallbackData.encode("herdr", "pane", machine_id, quote(pane_id, safe="")),
            home="menu:main",
        )
        await safe_edit_text(
            query,
            "✍️ Отправьте текст в Herdr pane следующим сообщением.",
            reply_markup=builder.build(),
        )
        return

    await safe_edit_text(query, "❌ Неизвестное действие Herdr.")


async def handle_form_callback(
    query, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    """Submit an option or start a free-text answer for an agent form."""
    if not args or args[0] not in ("answer", "text"):
        await safe_edit_text(query, "❌ Некорректный ответ формы.")
        return
    action = args[0]
    if action == "answer" and len(args) < 4:
        await safe_edit_text(query, "❌ Некорректный ответ формы.")
        return
    if action == "text" and len(args) < 3:
        await safe_edit_text(query, "❌ Некорректный ответ формы.")
        return

    form_id = args[1]
    try:
        field_index = int(args[2])
    except (TypeError, ValueError):
        await safe_edit_text(query, "❌ Некорректный ответ формы.")
        return

    thread_id = getattr(query.message, "message_thread_id", None)
    store = get_topic_store()
    record = (
        await store.get_by_thread(query.message.chat_id, thread_id)
        if store and thread_id
        else None
    )
    if not record or not store:
        await safe_edit_text(query, "❌ Форма не привязана к теме сессии.")
        return
    orchestrator = get_orchestrator()
    try:
        forms = await orchestrator.list_forms(record.session_id)
        form = next((item for item in forms if item.get("id") == form_id), None)
        if not form:
            await safe_edit_text(query, "❌ Форма уже закрыта.")
            return
        fields = form.get("fields") or []
        if field_index < 0 or field_index >= len(fields):
            await safe_edit_text(query, "❌ Поле формы больше не существует.")
            return
        field = fields[field_index]
        state = await store.get_state(query.message.chat_id, thread_id)
        multi = bool(
            state
            and state.state == "form_answers"
            and (state.data or {}).get("form_id") == form_id
        )

        if action == "text":
            if multi:
                data = dict(state.data or {})
                data["pending_text"] = field_index
                await store.set_state(
                    query.message.chat_id,
                    thread_id,
                    "form_answers",
                    data,
                )
            else:
                await store.set_state(
                    query.message.chat_id,
                    thread_id,
                    "form_text",
                    {"form_id": form_id, "field_index": field_index},
                )
            await safe_reply_text(
                query.message,
                "✍️ Отправьте свой ответ следующим сообщением.",
            )
            return

        option_index = int(args[3])
        option = (field.get("options") or [])[option_index]
        key = field.get("key")
        value = option.get("value")
        label = option.get("label") or value

        if multi:
            await record_answer(
                store=store,
                bot=query.get_bot(),
                message=query.message,
                chat_id=query.message.chat_id,
                thread_id=thread_id,
                session_id=record.session_id,
                state=state,
                form=form,
                field_index=field_index,
                value=value,
                label=label,
                orchestrator=orchestrator,
            )
            return

        await orchestrator.reply_form(record.session_id, form_id, {key: value})
        state = await store.get_state(query.message.chat_id, thread_id)
        if state and state.state == "form_text":
            await store.clear_state(query.message.chat_id, thread_id)
        await safe_edit_text(
            query,
            f"✅ Ответ отправлен: {label}",
        )
    except Exception as exc:  # noqa: BLE001
        await safe_edit_text(query, f"❌ {format_user_error(exc)}")


async def handle_chat_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Enter/leave the conversational chat mode."""
    from ..bot import get_db
    from ..state.manager import WizardManager

    action = args[0] if args else ""
    if action == "exit":
        await WizardManager(get_db()).clear(query.from_user.id)
        builder = MenuBuilder()
        builder.add_button("⚡ К сессиям", "menu:sessions", "")
        builder.add_navigation(home="menu:main")
        await safe_edit_text(
            query,
            "🚪 Вы вышли из режима чата. Команды снова доступны.",
            reply_markup=builder.build(),
        )
        return
    await safe_edit_text(query, "❌ Неизвестное действие чата.")


async def handle_session_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle session actions.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (action, session_id, ...)
    """
    if len(args) < 2:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    action = args[0]
    session_id = args[1]
    orchestrator = get_orchestrator()

    if action == "details":
        # Show session details
        from ..menu import create_session_card

        session = await orchestrator.get_session(session_id)

        # Get related data
        try:
            machine = await orchestrator.get_machine(session.owner_machine_id)
        except:
            machine = None

        try:
            project = await orchestrator.get_project(session.project_id)
        except:
            project = None

        text = create_session_card(session, machine, project)

        try:
            permissions = await orchestrator.list_permissions(session_id, status="pending")
            forms = (
                await orchestrator.list_forms(session_id, best_effort=True)
                if session.runtime_session_id
                else []
            )
        except OrchestratorAPIError:
            permissions, forms = [], []

        if permissions:
            text += "\n⏳ *Ожидают разрешения:*\n"
            for permission in permissions[:5]:
                text += f"• `{permission.runtime_permission_id}` — {permission.action}\n"
        if forms:
            text += "\n❓ *Вопросы агента:*\n"
            for form in forms[:5]:
                text += f"• `{form.get('id')}` — {form.get('title') or 'вопрос'}\n"

        # Action buttons based on status
        builder = MenuBuilder()

        if session.status.value == "running":
            builder.add_button("Пауза", CallbackData.encode("session", "pause", session_id), "⏸")
        elif session.status.value == "paused":
            builder.add_button("Продолжить", CallbackData.encode("session", "resume", session_id), "▶️")

        if session.status.value not in ["completed", "failed", "cancelled"]:
            builder.add_button("Остановить", CallbackData.encode("session", "stop", session_id), "🛑")
            builder.add_button("Завершить", CallbackData.encode("session", "complete", session_id), "✅")
            builder.add_row(
                InlineKeyboardButton(
                    "💬 Сообщения",
                    callback_data=CallbackData.encode("session", "messages", session_id),
                ),
                InlineKeyboardButton(
                    "🔄 Sync",
                    callback_data=CallbackData.encode("session", "sync", session_id),
                ),
            )
            builder.add_button(
                "🔄 Перенести",
                CallbackData.encode("session", "transfer", session_id),
                "",
            )

        terminal = session.status.value in ["completed", "failed", "cancelled"]
        archived = getattr(session, "archived_at", None) is not None
        if archived:
            builder.add_button(
                "♻️ Восстановить из истории",
                CallbackData.encode("session", "activate", session_id),
                "",
            )
        if not terminal and not archived and session.status.value in ["running", "ready", "paused", "waiting_user", "waiting_permission"]:
            builder.add_button(
                "💬 Войти в чат",
                CallbackData.encode("session", "chat", session_id),
                "",
            )
        if session.runtime_session_id:
            if not terminal:
                builder.add_button(
                    "✍️ Ответить",
                    CallbackData.encode("session", "reply", session_id),
                    "",
                )
            builder.add_button(
                "🖥 Herdr",
                CallbackData.encode("session", "herdr_help", session_id),
                "",
            )
        if terminal and not archived:
            builder.add_button(
                "▶️ Запустить",
                CallbackData.encode("session", "activate", session_id),
                "",
            )
            builder.add_button(
                "🗄 В архив",
                CallbackData.encode("session", "archive", session_id),
                "",
            )

        builder.add_navigation(back="menu:sessions", home="menu:main")

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "messages":
        session = await orchestrator.get_session(session_id)
        try:
            messages = await orchestrator.list_messages(session_id, limit=10, refresh=True)
        except OrchestratorAPIError as exc:
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
            return

        text = create_messages_card(session, messages, limit=8)
        builder = MenuBuilder()
        if session.status.value not in ["completed", "failed", "cancelled"]:
            builder.add_row(
                InlineKeyboardButton(
                    "💬 Войти в чат",
                    callback_data=CallbackData.encode("session", "chat", session_id),
                ),
                InlineKeyboardButton(
                    "✍️ Ответить",
                    callback_data=CallbackData.encode("session", "reply", session_id),
                ),
            )
        builder.add_button(
            "🔄 Обновить",
            CallbackData.encode("session", "messages", session_id),
            "",
        )
        if session.runtime_session_id:
            builder.add_button(
                "🖥 Herdr",
                CallbackData.encode("session", "herdr_help", session_id),
                "",
            )
        builder.add_navigation(back="menu:sessions", home="menu:main")
        await safe_edit_text(query, 
            text, reply_markup=builder.build(), parse_mode="Markdown"
        )

    elif action == "sync":
        try:
            result = await orchestrator.sync_session(session_id)
            await safe_answer(
                query,
                f"Сообщений: +{result.messages_added}, разрешений: {result.permissions_pending}, "
                f"вопросов: {result.forms_pending}",
                show_alert=True,
            )
        except Exception as exc:  # noqa: BLE001
            await safe_answer(
                query, f"❌ {format_user_error(exc)}", show_alert=True
            )
        await handle_session_action(query, context, ["details", session_id])

    elif action == "chat":
        from ..bot import get_db
        from ..state.manager import WizardManager

        await WizardManager(get_db()).set(
            query.from_user.id,
            "chat_mode",
            {"session_id": session_id, "chat_id": query.message.chat_id},
        )
        builder = MenuBuilder()
        builder.add_button("🚪 Выйти из чата", CallbackData.encode("chat", "exit"), "")
        await safe_edit_text(
            query,
            f"💬 *Режим чата*\n\nСессия: `{session_id}`\n\n"
            "Все сообщения уходят в сессию. Ответы модели будут приходить сюда. "
            "Для выхода нажмите кнопку или /exit.",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "reply":
        from ..bot import get_db
        from ..state.manager import WizardManager

        await WizardManager(get_db()).set(
            query.from_user.id, "session_reply", {"session_id": session_id}
        )
        builder = MenuBuilder()
        builder.add_button(
            "🔙 К сессии",
            CallbackData.encode("session", "details", session_id),
            "",
        )
        await safe_edit_text(
            query,
            f"✍️ *Ответ в сессию*\n\n`{session_id}`\n\n"
            "Отправьте текст следующим сообщением.",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "herdr_help":
        session = await orchestrator.get_session(session_id)
        if not session.runtime_session_id:
            await safe_edit_text(
                query,
                "❌ У сессии нет идентификатора среды выполнения. "
                "Запустите или восстановите сессию и повторите.",
            )
            return
        builder = MenuBuilder()
        builder.add_button(
            "🔙 К сессии",
            CallbackData.encode("session", "details", session_id),
            "",
        )
        await safe_edit_text(
            query,
            "🖥 *Открыть в Herdr*\n\n"
            "На машине-владельце создайте pane в Herdr и выполните:\n\n"
            f"`cd {session.working_dir}`\n"
            f"`opencode --session {session.runtime_session_id}`\n\n"
            "Оркестратор и Telegram работают с этой же OpenCode-сессией.",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "archive":
        await safe_edit_text(
            query,
            "🗄 *В архив?*\n\n"
            f"Сессия `{session_id}` исчезнет из активных, pane закроется, "
            "тема в Telegram будет удалена.\n\n"
            "Сообщения и история сохранятся — сессию можно восстановить "
            "из раздела «История».",
            reply_markup=MenuBuilder()
            .add_button(
                "🗄 Да, в архив",
                CallbackData.encode("session", "archive_confirm", session_id),
                "",
            )
            .add_button(
                "↩️ Отмена",
                CallbackData.encode("session", "archive_cancel", session_id),
                "",
            )
            .build(),
            parse_mode="Markdown",
        )

    elif action == "archive_cancel":
        await safe_edit_text(query, "↩️ Отменено. Сессия остаётся активной.")

    elif action == "archive_confirm":
        try:
            from ..bot import get_forum_service

            try:
                await orchestrator.archive_session(session_id)
            except OrchestratorAPIError as exc:
                await safe_edit_text(
                    query, f"❌ {format_user_error(exc)}"
                )
                return
            forum = get_forum_service()
            if forum:
                await forum.archive(session_id)
            await safe_edit_text(
                query,
                "🗄 Сессия отправлена в архив.\n\n"
                "Тема в Telegram удалена, pane закрыт. История и сообщения "
                "сохранены — восстановить можно из раздела «История».",
            )
            await safe_answer(query, "Сессия отправлена в архив")
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")

    elif action == "activate":
        machines = [
            m for m in await orchestrator.list_machines() if m.runtime_configured
        ]
        if not machines:
            await safe_edit_text(query, "❌ Нет машин с runtime.")
            return
        builder = MenuBuilder()
        for machine in machines:
            builder.add_button(
                f"{machine.name}{'' if machine.online_status else ' (offline)'}",
                CallbackData.encode("session", "activate_confirm", session_id, machine.id),
                "🖥",
            )
        builder.add_navigation(back=CallbackData.encode("session", "details", session_id), home="menu:main")
        await safe_edit_text(
            query,
            f"▶️ Где открыть сессию `{session_id}`?\n\n"
            "История будет перенесена, если выбрана другая машина.",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "activate_confirm" and len(args) >= 3:
        target = args[2]
        try:
            session = await orchestrator.activate_session(
                session_id, target_machine_id=target, request_id=str(uuid.uuid4())
            )
            from ..bot import get_forum_service, get_topic_store

            forum = get_forum_service()
            if forum:
                store = get_topic_store()
                record = await store.get_by_session(session_id) if store else None
                if not record or record.state != "active":
                    project = await orchestrator.get_project(session.project_id)
                    await forum.create(
                        session_id=session_id,
                        title=f"{project.name} · {session.owner_machine_id} · {session_id[-6:]}",
                        project_id=session.project_id,
                        machine_id=session.owner_machine_id,
                        pane_id=session.herdr_pane_id,
                        intro_text=f"Сессия {session_id} восстановлена из истории.",
                    )
            builder = MenuBuilder()
            builder.add_button(
                "💬 Войти в чат",
                CallbackData.encode("session", "chat", session_id),
                "",
            )
            builder.add_button(
                "📋 Детали",
                CallbackData.encode("session", "details", session_id),
                "",
            )
            pane_note = (
                ""
                if session.herdr_pane_id
                else "\n⚠️ Панель Herdr не открылась — проверьте помощник Herdr на машине."
            )
            await safe_edit_text(
                query,
                f"✅ Сессия открыта на `{session.owner_machine_id}`.\n"
                f"Среда выполнения: `{session.runtime_session_id}`\n"
                f"Панель Herdr: `{session.herdr_pane_id or '—'}`"
                f"{pane_note}",
                reply_markup=builder.build(),
                parse_mode="Markdown",
            )
        except OrchestratorAPIError as exc:
            if exc.details.get("code") == "target_unreachable":
                builder = MenuBuilder()
                builder.add_button(
                    "📦 Архивировать",
                    CallbackData.encode("session", "archive", session_id),
                    "",
                )
                builder.add_button(
                    "⏳ Перенести, когда включится",
                    CallbackData.encode("session", "defer", session_id, target),
                    "",
                )
                builder.add_button(
                    "❌ Отмена",
                    CallbackData.encode("session", "cancel_defer", session_id),
                    "",
                )
                await safe_edit_text(
                    query,
                    f"⚠️ {format_user_error(exc)}\n\n"
                    "Можно сохранить сессию в историю и восстановить её "
                    "автоматически, когда целевая машина станет доступна.",
                    reply_markup=builder.build(),
                )
                return
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")

    elif action == "transfer":
        machines = [
            machine
            for machine in await orchestrator.list_machines()
            if machine.runtime_configured
        ]
        session = await orchestrator.get_session(session_id)
        targets = [m for m in machines if m.id != session.owner_machine_id]
        if not targets:
            await safe_edit_text(query, "❌ Нет другой машины с настроенным runtime.")
            return
        builder = MenuBuilder()
        for machine in targets[:8]:
            builder.add_button(
                machine.name,
                CallbackData.encode("session", "transfer_confirm", session_id, machine.id),
                "🖥",
            )
        builder.add_navigation(back="menu:sessions", home="menu:main")
        await safe_edit_text(query, 
            f"🔄 Куда перенести `{session_id}`?",
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "transfer_confirm" and len(args) >= 3:
        target = args[2]
        try:
            session = await orchestrator.transfer_session(
                session_id,
                target_machine_id=target,
                request_id=str(uuid.uuid4()),
                transfer_runtime=True,
            )
            if session.owner_machine_id != target:
                await safe_edit_text(
                    query,
                    "❌ Перенос не применился: сессия осталась на "
                    f"`{session.owner_machine_id}`.",
                    parse_mode="Markdown",
                )
                return
            pane_note = (
                ""
                if session.herdr_pane_id
                else "\n⚠️ Панель Herdr не открылась — проверьте помощник Herdr на целевой машине."
            )
            await safe_edit_text(query, 
                f"✅ Сессия перенесена на `{target}`\n"
                f"Новая среда выполнения: `{session.runtime_session_id}`"
                f"{pane_note}",
                parse_mode="Markdown",
            )
            await write_audit(
                user_id=query.from_user.id,
                username=query.from_user.username,
                command="transfer",
                action="transfer",
                result="success",
                session_id=session_id,
            )
        except OrchestratorAPIError as exc:
            if exc.details.get("code") == "target_unreachable":
                builder = MenuBuilder()
                builder.add_button(
                    "📦 Архивировать",
                    CallbackData.encode("session", "archive", session_id),
                    "",
                )
                builder.add_button(
                    "⏳ Перенести, когда включится",
                    CallbackData.encode("session", "defer", session_id, target),
                    "",
                )
                builder.add_button(
                    "❌ Отмена",
                    CallbackData.encode("session", "cancel_defer", session_id),
                    "",
                )
                await safe_edit_text(
                    query,
                    f"⚠️ {format_user_error(exc)}\n\n"
                    "Можно сохранить сессию в историю и восстановить её "
                    "автоматически, когда целевая машина станет доступна.",
                    reply_markup=builder.build(),
                )
                return
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")

    elif action == "defer" and len(args) >= 3:
        target = args[2]
        try:
            from ..bot import get_forum_service

            result = await orchestrator.defer_transfer(
                session_id,
                target,
                request_id=str(uuid.uuid4()),
                auto_restore=get_config().history.auto_restore,
            )
            intent = result.get("deferred_restore") or {}
            auto_text = (
                "Восстановлю автоматически, когда машина включится."
                if intent.get("auto_restore", True)
                else "Восстановление — вручную из истории, когда машина включится."
            )
            forum = get_forum_service()
            if forum:
                await forum.archive(session_id)
                await forum.bot.send_message(
                    chat_id=forum.chat_id,
                    text=(
                        f"📦 Сессия `{session_id}` сохранена в историю. "
                        f"Цель: `{target}`.\n{auto_text}"
                    ),
                    parse_mode="Markdown",
                )
            await safe_answer(query, "Сессия сохранена в историю")
            await write_audit(
                user_id=query.from_user.id,
                username=query.from_user.username,
                command="transfer",
                action="defer",
                result="success",
                session_id=session_id,
            )
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")

    elif action == "cancel_defer":
        await safe_edit_text(
            query,
            "❎ Отменено. Сессия осталась на текущей машине.",
        )

    elif action in ["pause", "resume", "stop", "complete"]:
        # Show confirmation prompt
        from ..bot import get_db
        from ..db.models import UserState
        from sqlalchemy import select

        request_id = str(uuid.uuid4())
        user_id = query.from_user.id

        # Store pending action in user state
        db = get_db()

        async with db.get_session() as session:
            result = await session.execute(
                select(UserState).where(UserState.user_id == user_id)
            )
            user_state = result.scalar_one_or_none()

            if not user_state:
                user_state = UserState(
                    user_id=user_id,
                    state="awaiting_confirmation",
                    data={
                        "action": action,
                        "session_id": session_id,
                        "request_id": request_id,
                    }
                )
                session.add(user_state)
            else:
                user_state.state = "awaiting_confirmation"
                user_state.data = {
                    "action": action,
                    "session_id": session_id,
                    "request_id": request_id,
                }

            await session.commit()

        # Action labels
        action_labels = {
            "pause": "⏸ Приостановить",
            "resume": "▶️ Продолжить",
            "stop": "🛑 Остановить",
            "complete": "✅ Завершить задачу",
        }

        session_data = await orchestrator.get_session(session_id)
        project_short = session_data.project_id[:30] + "..." if len(session_data.project_id) > 30 else session_data.project_id

        text = (
            f"⚠️ **Подтверждение действия**\n\n"
            f"Действие: {action_labels.get(action, action)}\n"
            f"Сессия: `{session_id}`\n"
            f"Проект: `{project_short}`\n\n"
            f"Подтвердите действие:"
        )

        builder = (
            MenuBuilder()
            .add_button("✅ Подтвердить", CallbackData.encode("session", "confirm", session_id), "")
            .add_button("❌ Отменить", CallbackData.encode("session", "cancel", session_id), "")
            .add_navigation(back="menu:sessions", home="menu:main")
        )

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "confirm":
        # Execute pending action
        from ..bot import get_db
        from ..db.models import UserState, AuditLog
        from sqlalchemy import select

        user_id = query.from_user.id
        db = get_db()

        async with db.get_session() as session:
            result = await session.execute(
                select(UserState).where(UserState.user_id == user_id)
            )
            user_state = result.scalar_one_or_none()

            if not user_state or user_state.state != "awaiting_confirmation":
                await safe_edit_text(query, "❌ Нет ожидающего подтверждения действия")
                return

            pending_action = user_state.data.get("action")
            pending_session_id = user_state.data.get("session_id")
            request_id = user_state.data.get("request_id")

            # Clear state
            await session.delete(user_state)
            await session.commit()

        # Execute action
        try:
            if pending_action == "pause":
                result = await orchestrator.pause_session(pending_session_id, request_id)
                action_label = "приостановлена"
            elif pending_action == "resume":
                result = await orchestrator.resume_session(pending_session_id, request_id)
                action_label = "возобновлена"
            elif pending_action == "stop":
                result = await orchestrator.stop_session(pending_session_id, request_id)
                action_label = "остановлена"
            elif pending_action == "complete":
                result = await orchestrator.complete_session(pending_session_id, request_id)
                action_label = "завершена"
            else:
                await safe_edit_text(query, f"❌ Неизвестное действие: {pending_action}")
                return

            # Audit log
            async with db.get_session() as session:
                audit = AuditLog(
                    user_id=user_id,
                    username=query.from_user.username,
                    command="session_action",
                    session_id=pending_session_id,
                    action=pending_action,
                    result="success",
                )
                session.add(audit)
                await session.commit()

            text = f"✅ Сессия `{pending_session_id}` {action_label}"
            builder = MenuBuilder().add_navigation(back="menu:sessions", home="menu:main")

            await safe_edit_text(query, 
                text,
                reply_markup=builder.build(),
                parse_mode="Markdown",
            )

        except Exception as e:
            # Audit log error
            async with db.get_session() as session:
                audit = AuditLog(
                    user_id=user_id,
                    username=query.from_user.username,
                    command="session_action",
                    session_id=pending_session_id,
                    action=pending_action,
                    result="error",
                    error_message=str(e),
                )
                session.add(audit)
                await session.commit()

            await safe_edit_text(query, 
                f"❌ {format_user_error(e)}",
                parse_mode="Markdown",
            )

    elif action == "cancel":
        # Cancel pending action
        from ..bot import get_db
        from ..db.models import UserState
        from sqlalchemy import select

        user_id = query.from_user.id
        db = get_db()

        async with db.get_session() as session:
            result = await session.execute(
                select(UserState).where(UserState.user_id == user_id)
            )
            user_state = result.scalar_one_or_none()

            if user_state:
                await session.delete(user_state)
                await session.commit()

        text = "❌ Действие отменено"
        builder = MenuBuilder().add_navigation(back="menu:sessions", home="menu:main")

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )


async def handle_machine_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle machine actions.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (action, machine_id)
    """
    if len(args) < 2:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    action = args[0]
    machine_id = args[1]
    orchestrator = get_orchestrator()

    if action == "details":
        # Show machine details
        from ..menu import create_machine_card

        machine = await orchestrator.get_machine(machine_id)
        sessions = await orchestrator.list_sessions(machine_id=machine_id)

        text = create_machine_card(machine, sessions)
        builder = MenuBuilder()
        builder.add_button(
            "Аккаунты / авторизация",
            CallbackData.encode("machine", "auth", machine_id),
            "🔐",
        )
        builder.add_navigation(back="menu:machines", home="menu:main")

        await safe_edit_text(query, text, reply_markup=builder.build())

    elif action == "auth":
        try:
            credentials = await orchestrator.get_machine_auth(machine_id)
        except OrchestratorAPIError as exc:
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")
            return

        text = f"🔐 *Авторизация OpenCode*\nМашина: `{machine_id}`\n\n"
        builder = MenuBuilder()
        now_ms = int(datetime.now().timestamp() * 1000)
        for index, credential in enumerate(credentials):
            active = "✅" if credential.get("active") else "▫️"
            org = credential.get("org_name") or "—"
            email = credential.get("email") or "—"
            expires = credential.get("expires")
            if expires:
                expires_text = datetime.fromtimestamp(expires / 1000).strftime("%d.%m.%Y %H:%M")
                if expires < now_ms:
                    expires_text = "истёк"
            else:
                expires_text = "—"
            text += (
                f"{active} *{credential.get('label') or credential.get('id')}*\n"
                f"   {org} · {email}\n"
                f"   тип: {credential.get('auth_type') or '?'} · до: {expires_text}\n\n"
            )
            if not credential.get("active"):
                builder.add_button(
                    f"Активировать {credential.get('label') or index}",
                    CallbackData.encode("machine", "auth_activate", machine_id, str(index)),
                    "🔐",
                )
        if not credentials:
            text += "Нет сохранённых credentials.\nВыполните на машине: `opencode auth login`."
        text += (
            "\nℹ️ Остаток план-квоты Go OpenCode API не отдаёт. "
            "Для контроля задайте token-бюджет провайдера в /newbudget."
        )
        builder.add_navigation(back="menu:machines", home="menu:main")
        await safe_edit_text(query, text, reply_markup=builder.build())

    elif action == "auth_activate" and len(args) >= 3:
        index = int(args[2])
        try:
            credentials = await orchestrator.get_machine_auth(machine_id)
            if index >= len(credentials):
                await safe_edit_text(query, "❌ Credential больше недоступен.")
                return
            credential = credentials[index]
            await orchestrator.activate_machine_credential(
                machine_id, credential["id"]
            )
            await handle_machine_action(query, context, ["auth", machine_id])
        except Exception as exc:  # noqa: BLE001
            await safe_edit_text(query, f"❌ {format_user_error(exc)}")


async def handle_budget_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle budget actions.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (action, budget_id)
    """
    if len(args) < 2:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    action = args[0]
    budget_id = args[1]
    orchestrator = get_orchestrator()

    if action == "details":
        # Show budget details
        budget = await orchestrator.get_budget(budget_id)
        try:
            status = await orchestrator.get_budget_status(budget_id)
        except OrchestratorAPIError:
            status = None
        text = create_budget_card(budget, status)

        builder = MenuBuilder().add_navigation(back="menu:budgets", home="menu:main")

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )


async def handle_usage_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle usage actions.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (period)
    """
    if not args:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    period_key = args[0]
    orchestrator = get_orchestrator()

    # Map period to days
    period_map = {
        "yesterday": (1, "вчера"),
        "week": (7, "за неделю"),
        "month": (30, "за месяц"),
    }

    days, period_label = period_map.get(period_key, (1, "сегодня"))

    from ..menu import create_usage_chart, create_usage_summary_card, MenuItem

    summary = await orchestrator.get_usage_summary(days=days)
    text = create_usage_summary_card(summary, period=period_label)
    chart = create_usage_chart(summary, days=min(days, 7))
    if chart:
        text += "\n\n" + chart

    builder = (
        MenuBuilder()
        .add_row(
            MenuItem("Вчера", CallbackData.encode("usage", "yesterday"), "📅"),
            MenuItem("Неделя", CallbackData.encode("usage", "week"), "📅"),
            MenuItem("Месяц", CallbackData.encode("usage", "month"), "📅"),
        )
        .add_navigation(home="menu:main")
    )

    await safe_edit_text(query, 
        text,
        reply_markup=builder.build(),
        parse_mode="Markdown",
    )


async def handle_settings_action(query, context: ContextTypes.DEFAULT_TYPE, args: list[str]) -> None:
    """Handle settings actions.

    Args:
        query: Callback query
        context: Bot context
        args: Callback arguments (action, ...)
    """
    if not args:
        await safe_edit_text(query, "❌ Некорректный callback")
        return

    action = args[0]

    if action == "language":
        await safe_edit_text(
            query,
            "🌍 *Язык*\n\nСейчас поддерживается только русский (RU).\n"
            "EN появится в Web UI / Telegram Mini App (Phase 12).",
            reply_markup=MenuBuilder()
            .add_navigation(back="menu:settings", home="menu:main")
            .build(),
        )
        return

    if action == "timezone":
        zones = [
            "Europe/Moscow",
            "UTC",
            "Europe/London",
            "Europe/Berlin",
            "Asia/Almaty",
            "America/New_York",
        ]
        builder = MenuBuilder()
        for zone in zones:
            marker = "✅ " if zone == get_config().ui.timezone else ""
            builder.add_button(
                f"{marker}{zone}",
                CallbackData.encode("settings", "set_timezone", zone),
                "",
            )
        builder.add_navigation(back="menu:settings", home="menu:main")
        await safe_edit_text(
            query, "🕐 *Часовой пояс*\n\nВыберите:", reply_markup=builder.build()
        )
        return

    if action == "set_timezone" and len(args) >= 2:
        from pathlib import Path
        import yaml
        from ..preferences import set_timezone

        zone = args[1]
        set_timezone(zone)
        config = get_config()
        config.ui.timezone = zone
        config_path = Path.home() / ".config" / "herdr-gateway" / "config.yaml"
        try:
            data = yaml.safe_load(config_path.read_text()) or {}
            data.setdefault("ui", {})["timezone"] = zone
            config_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        except Exception as exc:  # noqa: BLE001
            logger.warning("timezone_persist_failed", error=str(exc))
        await write_audit(
            user_id=query.from_user.id,
            username=query.from_user.username,
            command="settings",
            action="set_timezone",
            result="success",
        )
        await handle_settings_action(query, context, ["subscriptions"])
        return

    if action == "subscriptions":
        # Show subscriptions management
        from ..bot import get_db
        from ..db.models import NotificationSubscription
        from sqlalchemy import select

        db = get_db()
        chat_id = query.message.chat_id

        # Get current subscriptions
        async with db.get_session() as session:
            result = await session.execute(
                select(NotificationSubscription).where(NotificationSubscription.chat_id == chat_id)
            )
            subscriptions = result.scalars().all()
        sub_dict = {sub.notification_type: sub.enabled for sub in subscriptions}

        # Notification types
        notification_types = {
            "budget_alert": "Превышение бюджета",
            "quota_exhausted": "Исчерпана квота",
            "session_waiting": "Сессия ждёт действия",
            "session_completed": "Сессия завершена",
            "session_failed": "Сессия упала",
            "session_transferred": "Сессия передана",
        }

        text = "🔔 **Управление подписками**\n\n"
        text += "Выберите тип уведомлений для изменения:\n"

        builder = MenuBuilder()

        for ntype, label in notification_types.items():
            enabled = sub_dict.get(ntype, True)
            icon = "✅" if enabled else "❌"
            toggle_action = "disable" if enabled else "enable"
            builder.add_button(
                f"{icon} {label}",
                CallbackData.encode("settings", "toggle", ntype, toggle_action),
                ""
            )

        builder.add_navigation(back="menu:settings", home="menu:main")

        await safe_edit_text(query, 
            text,
            reply_markup=builder.build(),
            parse_mode="Markdown",
        )

    elif action == "toggle":
        # Toggle subscription
        if len(args) < 3:
            await safe_edit_text(query, "❌ Некорректный callback")
            return

        notification_type = args[1]
        toggle_action = args[2]

        from ..bot import get_db
        from ..db.models import NotificationSubscription
        from sqlalchemy import select

        db = get_db()
        chat_id = query.message.chat_id

        # Find or create subscription
        async with db.get_session() as session:
            result = await session.execute(
                select(NotificationSubscription).where(
                    NotificationSubscription.chat_id == chat_id,
                    NotificationSubscription.notification_type == notification_type
                )
            )
            subscription = result.scalar_one_or_none()

            if not subscription:
                subscription = NotificationSubscription(
                    chat_id=chat_id,
                    notification_type=notification_type,
                    enabled=(toggle_action == "enable")
                )
                session.add(subscription)
            else:
                subscription.enabled = (toggle_action == "enable")

            await session.commit()

        # Show updated subscriptions
        await handle_settings_action(query, context, ["subscriptions"])



async def handle_permission_callback(
    query, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    """Approve or deny a permission from an inline notification button."""
    if len(args) < 2:
        await safe_edit_text(query, "❌ Некорректный callback разрешения")
        return

    action, permission_id = args[0], args[1]
    if action == "diff":
        try:
            permission = await get_orchestrator().get_permission_by_runtime_id(permission_id)
            diff = await get_orchestrator().get_session_diff(permission.logical_session_id)
            body = json.dumps(diff, ensure_ascii=False, indent=2)
            text = f"📄 *Изменения* `{permission.logical_session_id}`\n\n```\n{body[:3000]}\n```"
            if not diff:
                text = f"📄 *Изменения* `{permission.logical_session_id}`\n\nИзменений нет."
            await safe_reply_text(query.message, text)
        except Exception as exc:  # noqa: BLE001
            await safe_reply_text(query.message, f"❌ {format_user_error(exc)}")
        return

    if action not in ("approve", "deny", "always"):
        await safe_edit_text(query, "❌ Неизвестное действие разрешения")
        return

    approved = action in ("approve", "always")
    always = action == "always"
    try:
        result = await get_orchestrator().decide_permission_by_runtime_id(
            permission_id,
            approved=approved,
            always=always,
            request_id=f"perm:{permission_id}:{action}",
            actor=f"telegram:{query.from_user.id}",
        )
        label = "✅ Разрешено" if approved else "❌ Отклонено"
        await safe_edit_text(query, 
            f"{label}\n\nID запроса: `{permission_id}`",
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=query.from_user.id,
            username=query.from_user.username,
            command="permission_callback",
            action=action,
            result="success",
        )
    except Exception as exc:  # noqa: BLE001
        await safe_edit_text(query, f"❌ {format_user_error(exc)}")


async def _show_artifacts(query, config) -> None:
    """List SharedArtifacts projects."""
    from pathlib import Path

    if not config.artifacts.enabled:
        await safe_edit_text(query, "📦 Браузер артефактов отключён в конфиге.")
        return

    root = Path(config.artifacts.path)
    if not root.exists():
        await safe_edit_text(query, f"📦 Каталог артефактов не найден: `{root}`", parse_mode="Markdown")
        return

    projects = sorted(
        item.name for item in root.iterdir()
        if item.is_dir() and not item.name.startswith(".")
    )
    if not projects:
        await safe_edit_text(query, "📦 Артефактов пока нет.")
        return

    builder = MenuBuilder()
    for project in projects[:10]:
        builder.add_button(project, CallbackData.encode("art", "project", project), "📦")
    builder.add_navigation(home="menu:main")
    await safe_edit_text(query, 
        f"📦 *SharedArtifacts*\n\n{root}\n\nВыберите проект:",
        reply_markup=builder.build(),
        parse_mode="Markdown",
    )


async def handle_artifact_action(
    query, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    """Browse SharedArtifacts history and build metadata."""
    from pathlib import Path

    config = get_config()
    root = Path(config.artifacts.path)
    if not args:
        await _show_artifacts(query, config)
        return

    action = args[0]
    if action == "project" and len(args) >= 2:
        project = args[1]
        base = root / project
        history = base / "history"
        versions = (
            sorted((item for item in history.iterdir() if item.is_dir()), reverse=True)
            if history.exists()
            else []
        )
        latest = base / "latest"
        text = f"📦 *{project}*\n\n"
        build_info = latest / "build-info.txt"
        if build_info.exists():
            text += "```\n" + build_info.read_text(errors="replace")[:1500] + "\n```\n"
        else:
            text += "latest/build-info.txt отсутствует\n"

        builder = MenuBuilder()
        for index, version in enumerate(versions[: config.artifacts.max_history]):
            builder.add_button(
                version.name,
                CallbackData.encode("art", "version", project, str(index)),
                "🕓",
            )
        builder.add_navigation(back="menu:artifacts", home="menu:main")
        await safe_edit_text(query, 
            text[:4000], reply_markup=builder.build(), parse_mode="Markdown"
        )
        return

    if action == "version" and len(args) >= 3:
        project, index = args[1], int(args[2])
        history = root / project / "history"
        versions = (
            sorted((item for item in history.iterdir() if item.is_dir()), reverse=True)
            if history.exists()
            else []
        )
        if index >= len(versions):
            await safe_edit_text(query, "❌ Версия не найдена")
            return
        version_dir = versions[index]
        parts = [f"📦 *{project}* / `{version_dir.name}`\n"]
        for filename in ("build-info.txt", "manifest.sha256"):
            path = version_dir / filename
            if path.exists():
                parts.append(
                    f"\n*{filename}:*\n```\n{path.read_text(errors='replace')[:1800]}\n```"
                )
        builder = MenuBuilder().add_navigation(
            back=CallbackData.encode("art", "project", project), home="menu:main"
        )
        await safe_edit_text(query, 
            "".join(parts)[:4000], reply_markup=builder.build(), parse_mode="Markdown"
        )
        return

    await safe_edit_text(query, "❌ Неизвестное действие артефактов")


from .wizard import handle_new_callback  # noqa: E402  (avoid circular import at module load)


async def handle_error(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log unexpected Telegram handler errors and tell the user."""
    logger.error("telegram_handler_error", error=str(context.error), exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await safe_reply_text(update.effective_message, 
            "❌ Внутренняя ошибка обработчика. Подробности в логах."
        )
