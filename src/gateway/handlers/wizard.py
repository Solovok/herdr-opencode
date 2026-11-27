"""Multi-step dialogs (FSM) for creating sessions and budgets."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from urllib.parse import quote
from typing import Any, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from ..logging_setup import get_logger
from ..menu import CallbackData, MenuBuilder, create_session_card
from ..user_errors import format_user_error
from .common import authorized, safe_edit_text, safe_reply_text, write_audit

logger = get_logger(__name__)


def _wizard():
    from ..bot import get_db
    from ..state.manager import WizardManager

    return WizardManager(get_db())


def _orchestrator():
    from ..bot import get_orchestrator

    return get_orchestrator()


def _buttons(rows: list[list[tuple[str, str]]], back: Optional[str] = None) -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton(label, callback_data=data) for label, data in row]
        for row in rows
    ]
    nav = []
    if back:
        nav.append(InlineKeyboardButton("🔙 Назад", callback_data=back))
    nav.append(InlineKeyboardButton("❌ Отмена", callback_data="new:cancel"))
    keyboard.append(nav)
    return InlineKeyboardMarkup(keyboard)


async def start_new_session(message, user_id: int) -> None:
    """Entry point for the new-session wizard."""
    try:
        projects = await _orchestrator().list_projects()
    except Exception as exc:  # noqa: BLE001
        await safe_reply_text(message, f"❌ {format_user_error(exc)}")
        return

    await _wizard().set(user_id, "new_session:project", {})

    rows = [
        [(project.name, CallbackData.encode("new", "project", project.id))]
        for project in projects[:10]
    ]
    rows.append([("➕ Новый проект", CallbackData.encode("new", "project_new"))])
    await safe_reply_text(message, 
        "➕ *Новая сессия*\n\nШаг 1/6: выберите проект",
        reply_markup=_buttons(rows),
        parse_mode="Markdown",
    )


async def start_new_project(message, user_id: int) -> None:
    """Start the project-creation wizard."""
    await _wizard().set(user_id, "new_project:id", {})
    await safe_reply_text(
        message,
        "📁 *Новый проект*\n\n"
        "Шаг 1/4: отправьте ID проекта\n"
        "Латиница, цифры, `_` и `-`, например `my-project`.",
        reply_markup=_buttons([]),
        parse_mode="Markdown",
    )


MODEL_PAGE_SIZE = 6


def _format_tokens(value) -> str:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return "?"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.0f}K"
    return str(value)


def _model_label(model: dict) -> str:
    name = (model.get("name") or model.get("id") or "model")[:26]
    limit = model.get("limit") or {}
    context = _format_tokens(limit.get("context")) if isinstance(limit, dict) else "?"
    output = _format_tokens(limit.get("output")) if isinstance(limit, dict) else "?"
    limits = f"{context}/{output}" if output != "?" else context
    cost = model.get("cost") or []
    price = ""
    if cost and isinstance(cost[0], dict):
        price_in = cost[0].get("input")
        price_out = cost[0].get("output")
        if price_in is not None and price_out is not None:
            estimate = (float(price_in) + float(price_out)) * 0.1
            price = f" · ~${estimate:.3f}/100K"
    return f"{name} · {limits}{price}"[:60]


def _provider_rows(data: dict) -> list[list[tuple[str, str]]]:
    rows = []
    for index, provider in enumerate(data.get("providers") or []):
        rows.append(
            [
                (
                    f"{provider.get('name')} ({provider.get('count', 0)})",
                    CallbackData.encode("new", "provider", str(index)),
                )
            ]
        )
    return rows


async def _render_provider_step(query, data: dict, user_id: int) -> None:
    await _wizard().set(user_id, "new_session:provider", data)
    await safe_edit_text(
        query,
        f"➕ *Новая сессия*\n\n"
        f"✅ Проект: {data.get('project_name')}\n"
        f"📂 Папка: `{data.get('working_dir')}`\n"
        f"✅ Машина: {data.get('machine_id')}\n"
        f"Шаг 3/6: выберите провайдера",
        reply_markup=_buttons(_provider_rows(data), back="new:back"),
    )


async def _render_model_page(query, data: dict, user_id: int, page: int) -> None:
    models = data.get("models") or []
    if not models:
        await safe_edit_text(query, "❌ У провайдера нет доступных моделей.")
        return
    total_pages = max(1, (len(models) + MODEL_PAGE_SIZE - 1) // MODEL_PAGE_SIZE)
    page = min(max(page, 0), total_pages - 1)
    data["model_page"] = page
    rows = []
    start = page * MODEL_PAGE_SIZE
    for index in range(start, min(start + MODEL_PAGE_SIZE, len(models))):
        model = models[index]
        rows.append(
            [( _model_label(model), CallbackData.encode("new", "model", str(index)) )]
        )
    nav = []
    if page > 0:
        nav.append(("◀️", CallbackData.encode("new", "model_page", str(page - 1))))
    if page + 1 < total_pages:
        nav.append(("▶️", CallbackData.encode("new", "model_page", str(page + 1))))
    if nav:
        rows.append(nav)
    await _wizard().set(user_id, "new_session:model", data)
    await safe_edit_text(
        query,
        f"➕ *Новая сессия*\n\n"
        f"✅ Проект: {data.get('project_name')}\n"
        f"📂 Папка: `{data.get('working_dir')}`\n"
        f"✅ Машина: {data.get('machine_id')}\n"
        f"✅ Провайдер: {data.get('provider_name')}\n"
        f"Шаг 4/6: выберите модель ({page + 1}/{total_pages})\n\n"
        f"_Формат: модель · контекст/max output · ~$ за 100K. "
        f"Цены списочные; для подписки Go могут не тарифицироваться._",
        reply_markup=_buttons(rows, back="new:back"),
    )


async def handle_new_callback(
    query, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    """Route callbacks for new-session and new-budget wizards."""
    user_id = query.from_user.id
    if not args:
        return

    action = args[0]
    wizard = _wizard()

    if action == "cancel":
        await wizard.clear(user_id)
        await safe_edit_text(query, "❌ Диалог отменён")
        return

    state = await wizard.get(user_id)
    data = dict(state.data or {}) if state else {}

    if action == "back":
        if state is None:
            await safe_edit_text(query, "❌ Диалог не найден. /cancel")
            return
        step = state.state
        if step in ("new_session:machine",):
            await start_new_session(query.message, user_id)
            return
        if step == "new_session:provider":
            await handle_new_callback(query, context, ["project", data.get("project_id", "")])
            return
        if step == "new_session:model":
            await _render_provider_step(query, data, user_id)
            return
        if step in ("new_session:task", "new_session:working_dir"):
            await _render_model_page(query, data, user_id, data.get("model_page", 0))
            return
        if step == "new_session:confirm":
            await wizard.set(user_id, "new_session:task", data)
            await safe_edit_text(
                query,
                "Шаг 5/6: отправьте описание задачи текстом",
                reply_markup=_buttons([], back="new:back"),
            )
            return
        if step in ("new_budget:entity", "new_budget:scope"):
            await start_new_budget(query.message, user_id)
            return
        if step == "new_budget:resource":
            if data.get("scope") == "global":
                await start_new_budget(query.message, user_id)
            else:
                await _budget_choose_entity(
                    query, user_id, data.get("scope", "global"), data
                )
            return
        if step == "new_budget:amount":
            await _budget_ask_resource(query, user_id, data)
            return
        if step == "new_budget:period":
            await wizard.set(user_id, "new_budget:amount", data)
            await safe_edit_text(
                query,
                _budget_amount_prompt(data),
                reply_markup=_buttons([], back="new:back"),
            )
            return
        if step == "new_budget:confirm":
            await wizard.set(user_id, "new_budget:period", data)
            await safe_edit_text(
                query,
                "Выберите период:",
                reply_markup=_budget_period_buttons(),
            )
            return
        await safe_edit_text(query, "❌ Назад недоступно на этом шаге. /cancel")
        return

    if action == "start":
        await start_new_session(query.message, user_id)
        return

    if action == "budget_start":
        await start_new_budget(query.message, user_id)
        return

    if action == "project_new":
        await start_new_project(query.message, user_id)
        return

    if action == "project" and len(args) >= 2:
        project = await _orchestrator().get_project(args[1])
        data["project_id"] = project.id
        data["project_name"] = project.name
        data["working_dir"] = project.working_dir
        await wizard.set(user_id, "new_session:machine", data)

        machines = [
            machine
            for machine in await _orchestrator().list_machines()
            if machine.runtime_configured
        ]
        if not machines:
            await safe_edit_text(query, 
                "❌ Нет машин с настроенным runtime. Настройте OpenCode API на машине."
            )
            return
        rows = [
            [
                (
                    f"{machine.name}{'' if machine.online_status else ' (offline)'}",
                    CallbackData.encode("new", "machine", machine.id),
                )
            ]
            for machine in machines[:10]
        ]
        await safe_edit_text(query, 
            f"➕ *Новая сессия*\n\n"
            f"✅ Проект: {project.name}\n"
            f"Шаг 2/6: выберите машину",
            reply_markup=_buttons(rows, back="new:back"),
            parse_mode="Markdown",
        )
        return

    if action == "machine" and len(args) >= 2:
        machine_id = args[1]
        data["machine_id"] = machine_id
        models = await _orchestrator().get_machine_models(machine_id)
        if not models:
            await safe_edit_text(query, "❌ Машина не вернула список моделей.")
            return
        providers: dict[str, dict] = {}
        for model in models:
            provider_id = model.get("provider_id") or "unknown"
            entry = providers.setdefault(
                provider_id,
                {
                    "id": provider_id,
                    "name": model.get("provider_name") or provider_id,
                    "count": 0,
                },
            )
            entry["count"] += 1
        data["all_models"] = models
        data["providers"] = sorted(providers.values(), key=lambda p: p["name"].lower())
        data["model_page"] = 0
        await _render_provider_step(query, data, user_id)
        return

    if action == "provider" and len(args) >= 2:
        index = int(args[1])
        providers = data.get("providers") or []
        if index >= len(providers):
            await safe_edit_text(query, "❌ Провайдер больше недоступен, начните заново: /new")
            return
        provider = providers[index]
        data["provider_id"] = provider["id"]
        data["provider_name"] = provider["name"]
        data["models"] = [
            model
            for model in (data.get("all_models") or [])
            if (model.get("provider_id") or "unknown") == provider["id"]
        ]
        await _render_model_page(query, data, user_id, 0)
        return

    if action == "model_page" and len(args) >= 2:
        await _render_model_page(query, data, user_id, int(args[1]))
        return

    if action == "model" and len(args) >= 2:
        index = int(args[1])
        models = data.get("models") or []
        if index >= len(models):
            await safe_edit_text(query, "❌ Модель больше недоступна, начните заново: /new")
            return
        model = models[index]
        data["model_id"] = model.get("id")
        data["provider_id"] = model.get("provider_id")
        data["model_name"] = model.get("name") or model.get("id")

        if data.get("working_dir"):
            await wizard.set(user_id, "new_session:task", data)
            await safe_edit_text(query, 
                f"➕ *Новая сессия*\n\n"
                f"✅ Проект: {data.get('project_name')}\n"
                f"✅ Машина: {data['machine_id']}\n"
                f"✅ Модель: {data['model_name']}\n"
                f"Шаг 5/6: отправьте описание задачи текстом",
                reply_markup=_buttons([], back="new:back"),
                parse_mode="Markdown",
            )
        else:
            await wizard.set(user_id, "new_session:working_dir", data)
            await safe_edit_text(query, 
                f"➕ *Новая сессия*\n\n"
                f"✅ Проект: {data.get('project_name')}\n"
                f"✅ Машина: {data['machine_id']}\n"
                f"✅ Модель: {data['model_name']}\n"
                f"Шаг 5/6: отправьте рабочий каталог на машине текстом",
                reply_markup=_buttons([], back="new:back"),
                parse_mode="Markdown",
            )
        return

    if action == "confirm":
        await _create_session(query, data)
        return

    if action == "budget_scope" and len(args) >= 2:
        await _budget_choose_entity(query, user_id, args[1], data)
        return

    if action == "budget_entity" and len(args) >= 2:
        data["entity_id"] = args[1]
        await _budget_ask_resource(query, user_id, data)
        return

    if action == "budget_resource" and len(args) >= 2:
        if args[1] not in {"cost", "tokens", "requests"}:
            await safe_edit_text(query, "❌ Неизвестный тип лимита.")
            return
        data["resource_type"] = args[1]
        await wizard.set(user_id, "new_budget:amount", data)
        await safe_edit_text(
            query,
            _budget_amount_prompt(data),
            reply_markup=_buttons([], back="new:back"),
            parse_mode="Markdown",
        )
        return

    if action == "budget_period" and len(args) >= 2:
        data["period"] = args[1]
        data["name"] = f"{data.get('scope')} budget {datetime.utcnow():%Y-%m-%d}"
        await wizard.set(user_id, "new_budget:confirm", data)
        await safe_edit_text(query, 
            _budget_summary(data),
            reply_markup=_buttons(
                [[("✅ Создать", CallbackData.encode("new", "budget_confirm"))]],
                back="new:back",
            ),
            parse_mode="Markdown",
        )
        return

    if action == "budget_confirm":
        await _create_budget(query, data)
        return

    await safe_edit_text(query, "❌ Неизвестный шаг диалога. Начните заново: /new")


async def handle_text_input(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle free-text steps of the wizard."""
    if not authorized(update):
        return
    from ..forum.router import handle_forum_text

    if await handle_forum_text(update, context):
        return
    user_id = update.effective_user.id
    state = await _wizard().get(user_id)
    if not state:
        await safe_reply_text(update.message, 
            "Используйте /start для меню или /new для создания сессии."
        )
        return

    data = dict(state.data or {})
    text = (update.message.text or "").strip()

    if state.state == "chat_mode":
        session_id = data.get("session_id")
        if not session_id:
            await _wizard().clear(user_id)
            await safe_reply_text(update.message, "❌ Сессия не найдена.")
            return
        try:
            await _orchestrator().send_message(
                session_id, text, request_id=str(uuid.uuid4()), actor="telegram"
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("chat_mode_send_failed", error=str(exc), session_id=session_id)
            await safe_reply_text(update.message, f"❌ {format_user_error(exc)}")
        return

    if state.state == "pane_reply":
        machine_id = data.get("machine_id")
        pane_id = data.get("pane_id")
        if not machine_id or not pane_id:
            await _wizard().clear(user_id)
            await safe_reply_text(
                update.message,
                "❌ Панель Herdr не найдена. Откройте сессию заново "
                "командой /open.",
            )
            return
        try:
            await _orchestrator().send_herdr_pane(machine_id, pane_id, text)
            await _wizard().clear(user_id)
            await safe_reply_text(
                update.message,
                f"✅ Отправлено в Herdr pane `{pane_id}`.",
                reply_markup=_buttons(
                    [[
                        (
                            "🖥 К pane",
                            CallbackData.encode(
                                "herdr", "pane", machine_id, quote(pane_id, safe="")
                            ),
                        )
                    ]]
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("pane_reply_failed", error=str(exc), pane_id=pane_id)
            await safe_reply_text(update.message, f"❌ {format_user_error(exc)}")
        return

    if state.state == "session_reply":
        session_id = data.get("session_id")
        if not session_id:
            await _wizard().clear(user_id)
            await safe_reply_text(update.message, "❌ Сессия не найдена.")
            return
        try:
            message = await _orchestrator().send_message(
                session_id, text, request_id=str(uuid.uuid4()), actor="telegram"
            )
            await _wizard().clear(user_id)
            await safe_reply_text(
                update.message,
                f"✅ Отправлено в `{session_id}` (сообщение #{message.id})",
                reply_markup=_buttons(
                    [[("📋 К сессии", CallbackData.encode("session", "details", session_id))]]
                ),
            )
            await write_audit(
                user_id=user_id,
                username=update.effective_user.username,
                command="reply",
                action="send",
                result="success",
                session_id=session_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("session_reply_failed", error=str(exc), session_id=session_id)
            await safe_reply_text(update.message, f"❌ {format_user_error(exc)}")
        return

    if state.state == "new_project:id":
        project_id = text.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_id):
            await safe_reply_text(
                update.message,
                "❌ ID должен начинаться с буквы/цифры и содержать только латиницу, цифры, _ и -.",
            )
            return
        data["project_id"] = project_id
        await _wizard().set(user_id, "new_project:name", data)
        await safe_reply_text(update.message, "Шаг 2/4: отправьте название проекта:")
        return

    if state.state == "new_project:name":
        if not text:
            await safe_reply_text(update.message, "❌ Название не может быть пустым.")
            return
        data["project_name"] = text
        await _wizard().set(user_id, "new_project:working_dir", data)
        await safe_reply_text(
            update.message,
            "Шаг 3/4: отправьте абсолютный путь к папке проекта на машинах:\n"
            "например `/home/user/Документы/FreeLance/my-project`.",
        )
        return

    if state.state == "new_project:working_dir":
        if not text.startswith("/"):
            await safe_reply_text(update.message, "❌ Путь должен быть абсолютным.")
            return
        data["working_dir"] = text.rstrip("/") or "/"
        await _wizard().set(user_id, "new_project:repo_url", data)
        await safe_reply_text(
            update.message,
            "Шаг 4/4: отправьте Git remote URL или `-`, чтобы пропустить:",
            parse_mode="Markdown",
        )
        return

    if state.state == "new_project:repo_url":
        from ..client.models import ProjectCreateRequest

        working_dir = data["working_dir"]
        repo_url = text if text != "-" else f"file://{working_dir}"
        try:
            project = await _orchestrator().create_project(
                ProjectCreateRequest(
                    id=data["project_id"],
                    name=data["project_name"],
                    repo_url=repo_url,
                    working_dir=working_dir,
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("project_create_failed", error=str(exc))
            await safe_reply_text(update.message, f"❌ {format_user_error(exc)}")
            return
        await _wizard().clear(user_id)
        await safe_reply_text(
            update.message,
            f"✅ Проект создан: *{project.name}*\n"
            f"ID: `{project.id}`\n"
            f"Папка: `{project.working_dir}`\n\n"
            "Теперь можно создать сессию.",
            reply_markup=_buttons(
                [[("➕ Новая сессия", CallbackData.encode("new", "start"))]]
            ),
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=user_id,
            username=update.effective_user.username,
            command="newproject",
            action="create",
            result="success",
        )
        return

    if state.state == "new_session:working_dir":
        if not text.startswith("/"):
            await safe_reply_text(update.message, 
                "❌ Рабочий каталог должен быть абсолютным путём (начинаться с /)."
            )
            return
        data["working_dir"] = text
        await _wizard().set(user_id, "new_session:task", data)
        await safe_reply_text(update.message, 
            "Шаг 5/6: отправьте описание задачи текстом"
        )
        return

    if state.state == "new_session:task":
        data["task"] = text
        await _wizard().set(user_id, "new_session:confirm", data)
        await safe_reply_text(update.message, 
            "➕ *Проверьте параметры:*\n\n"
            f"📁 Проект: {data.get('project_name')}\n"
            f"🖥 Машина: {data.get('machine_id')}\n"
            f"🤖 Модель: {data.get('model_name')}\n"
            f"📂 Каталог: `{data.get('working_dir')}`\n"
            f"📝 Задача: {text[:500]}\n\n"
            "Запустить сессию?",
            reply_markup=_buttons(
                [[("▶️ Запустить", CallbackData.encode("new", "confirm"))]],
                back="new:back",
            ),
            parse_mode="Markdown",
        )
        return

    if state.state == "new_budget:amount":
        try:
            amount = float(text.replace(",", "."))
            if amount <= 0:
                raise ValueError
        except ValueError:
            await safe_reply_text(update.message, "❌ Введите положительное число.")
            return
        data["amount"] = amount
        await _wizard().set(user_id, "new_budget:period", data)
        await safe_reply_text(update.message, 
            "Выберите период:",
            reply_markup=_budget_period_buttons(),
        )
        return

    if state.state == "new_budget:entity":
        data["entity_id"] = text
        await _wizard().set(user_id, "new_budget:resource", data)
        await _budget_ask_resource_reply(update.message, user_id, data)
        return

    await safe_reply_text(update.message, "❌ Неизвестный шаг диалога. /cancel для отмены.")


async def start_new_budget(message, user_id: int) -> None:
    await _wizard().set(user_id, "new_budget:scope", {})
    rows = [
        [("🌍 Global", CallbackData.encode("new", "budget_scope", "global"))],
        [("📁 Project", CallbackData.encode("new", "budget_scope", "project"))],
        [("⚡ Session", CallbackData.encode("new", "budget_scope", "session"))],
        [("👤 Account", CallbackData.encode("new", "budget_scope", "account"))],
        [("🏢 Provider", CallbackData.encode("new", "budget_scope", "provider"))],
        [("🤖 Model", CallbackData.encode("new", "budget_scope", "model"))],
    ]
    await safe_reply_text(message, 
        "💰 *Новый бюджет*\n\nШаг 1/6: выберите область",
        reply_markup=_buttons(rows),
        parse_mode="Markdown",
    )


async def _budget_choose_entity(
    query, user_id: int, scope: str, data: dict
) -> None:
    data["scope"] = scope
    wizard = _wizard()

    if scope == "global":
        data["entity_id"] = ""
        await _budget_ask_resource(query, user_id, data)
        return

    orchestrator = _orchestrator()
    if scope == "project":
        items = [
            (project.name, project.id)
            for project in await orchestrator.list_projects()
        ]
    elif scope == "session":
        items = [
            (f"{session.project_id} · {session.id[-8:]}", session.id)
            for session in await orchestrator.list_sessions()
        ]
    elif scope == "provider":
        providers = await orchestrator.list_providers()
        if not providers:
            for machine in await orchestrator.list_machines():
                if machine.runtime_configured:
                    try:
                        await orchestrator.get_machine_providers(machine.id)
                    except Exception:  # noqa: BLE001 - best effort sync
                        pass
            providers = await orchestrator.list_providers()
        items = [
            (provider.get("name") or provider.get("id"), provider.get("id"))
            for provider in providers
            if provider.get("id")
        ]
    elif scope == "model":
        data["entity_id"] = ""
        await wizard.set(user_id, "new_budget:entity", data)
        await safe_edit_text(query, 
            "Введите ID модели текстом (например, deepseek-v4.1-flash):",
            reply_markup=_buttons([], back="new:back"),
        )
        return
    else:
        data["entity_id"] = ""
        await wizard.set(user_id, "new_budget:entity", data)
        await safe_edit_text(query, 
            "Введите ID аккаунта текстом:",
            reply_markup=_buttons([], back="new:back"),
        )
        return

    if not items:
        await safe_edit_text(query, "❌ Нет доступных сущностей для этой области.")
        return

    await wizard.set(user_id, "new_budget:entity", data)
    rows = [
        [(name, CallbackData.encode("new", "budget_entity", entity_id))]
        for name, entity_id in items[:10]
    ]
    await safe_edit_text(query, 
        f"Выберите {scope}:",
        reply_markup=_buttons(rows, back="new:back"),
    )


def _budget_unit(data: dict) -> str:
    return {
        "tokens": "токенов",
        "requests": "запросов",
        "cost": "USD",
    }.get(data.get("resource_type"), "USD")


def _budget_period_buttons() -> list[list[tuple[str, str]]]:
    return [
        [
            ("День", CallbackData.encode("new", "budget_period", "day")),
            ("Неделя", CallbackData.encode("new", "budget_period", "week")),
        ],
        [
            ("Месяц", CallbackData.encode("new", "budget_period", "month")),
            ("Lifetime", CallbackData.encode("new", "budget_period", "lifetime")),
        ],
    ]


def _budget_resource_buttons() -> list[list[tuple[str, str]]]:
    return [
        [("💵 Стоимость (USD)", CallbackData.encode("new", "budget_resource", "cost"))],
        [("🔤 Токены", CallbackData.encode("new", "budget_resource", "tokens"))],
        [("🔢 Запросы", CallbackData.encode("new", "budget_resource", "requests"))],
    ]


def _budget_amount_prompt(data: dict) -> str:
    return (
        "💰 *Новый бюджет*\n\n"
        f"Область: {data.get('scope')} · {data.get('entity_id') or 'global'}\n"
        f"Ресурс: {data.get('resource_type')}\n"
        f"Введите лимит числом ({_budget_unit(data)}; например, 50):"
    )


async def _budget_ask_resource(query, user_id: int, data: dict) -> None:
    data["resource_type"] = ""
    await _wizard().set(user_id, "new_budget:resource", data)
    await safe_edit_text(
        query,
        "💰 *Новый бюджет*\n\n"
        f"Область: {data.get('scope')} · {data.get('entity_id') or 'global'}\n"
        "Шаг 3/6: выберите тип лимита",
        reply_markup=_buttons(_budget_resource_buttons(), back="new:back"),
        parse_mode="Markdown",
    )


async def _budget_ask_resource_reply(message, user_id: int, data: dict) -> None:
    data["resource_type"] = ""
    await _wizard().set(user_id, "new_budget:resource", data)
    await safe_reply_text(
        message,
        "💰 *Новый бюджет*\n\n"
        f"Область: {data.get('scope')} · {data.get('entity_id') or 'global'}\n"
        "Шаг 3/6: выберите тип лимита",
        reply_markup=_buttons(_budget_resource_buttons(), back="new:back"),
        parse_mode="Markdown",
    )


async def _create_session(query, data: dict) -> None:
    user_id = query.from_user.id
    if not all(
        data.get(key)
        for key in ("project_id", "machine_id", "model_id", "working_dir", "task")
    ):
        await safe_edit_text(query, "❌ Данные диалога потеряны. Начните заново: /new")
        return

    session_id = f"sess-{uuid.uuid4().hex[:12]}"
    try:
        from ..client.models import CreateSessionRequest

        session = await _orchestrator().create_session(
            CreateSessionRequest(
                id=session_id,
                project_id=data["project_id"],
                owner_machine_id=data["machine_id"],
                runtime_type="opencode",
                provider_id=data.get("provider_id"),
                model_id=data["model_id"],
                working_dir=data["working_dir"],
                start_runtime=True,
                initial_prompt=data["task"],
            )
        )
        await _wizard().clear(user_id)
        card = create_session_card(session)
        from ..bot import get_forum_service

        forum = get_forum_service()
        if forum:
            try:
                topic = await forum.create(
                    session_id=session.id,
                    title=f"{data.get('project_name') or data['project_id']} · "
                    f"{data['machine_id']} · {session.id[-6:]}",
                    project_id=data["project_id"],
                    machine_id=data["machine_id"],
                    pane_id=session.herdr_pane_id,
                    intro_text=(
                        f"Сессия {session.id}\n"
                        f"Проект: {data.get('project_name') or data['project_id']}\n"
                        f"Машина: {data['machine_id']}\n"
                        f"Модель: {data.get('model_name') or data['model_id']}\n\n"
                        "Обычный текст уходит в модель. Управление — /help или панель."
                    ),
                )
                card += f"\n\n🪟 Тема создана: `{topic.thread_id}`"
            except Exception as exc:  # noqa: BLE001
                logger.error("forum_topic_create_failed", error=str(exc), session_id=session.id)
                card += f"\n\n⚠️ {format_user_error(exc)}"
        await safe_edit_text(query, 
            card,
            reply_markup=_buttons(
                [
                    [("💬 Войти в чат", CallbackData.encode("session", "chat", session.id))],
                    [("📋 Детали", CallbackData.encode("session", "details", session.id))],
                ]
            ),
            parse_mode="Markdown",
        )
        await write_audit(
            user_id=user_id,
            username=query.from_user.username,
            command="new_session",
            action="create",
            result="success",
            session_id=session.id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("session_create_failed", error=str(exc), exc_info=True)
        await safe_edit_text(query, f"❌ {format_user_error(exc)}")
        await write_audit(
            user_id=user_id,
            username=query.from_user.username,
            command="new_session",
            action="create",
            result="error",
            error=str(exc),
        )


async def _create_budget(query, data: dict) -> None:
    user_id = query.from_user.id
    try:
        from ..client.models import CreateBudgetRequest

        scope = data["scope"]
        resource_type = data.get("resource_type") or "cost"
        request = CreateBudgetRequest(
            name=data.get("name") or f"{scope} budget",
            budget_type=scope,
            resource_type=resource_type,
            period=data["period"],
            limit_amount=float(data["amount"]),
            currency="USD" if resource_type == "cost" else None,
            project_id=data["entity_id"] if scope == "project" else None,
            session_id=data["entity_id"] if scope == "session" else None,
            account_id=data["entity_id"] if scope == "account" else None,
            provider_id=data["entity_id"] if scope == "provider" else None,
            model_id=data["entity_id"] if scope == "model" else None,
        )
        budget = await _orchestrator().create_budget(request)
        await _wizard().clear(user_id)
        await safe_edit_text(query, 
            f"✅ Бюджет создан: *{budget.name}*\n"
            f"Лимит: {budget.limit_amount:.2f} {_budget_unit(data)}\n"
            f"Период: {budget.period}",
            parse_mode="Markdown",
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("budget_create_failed", error=str(exc), exc_info=True)
        await safe_edit_text(query, f"❌ {format_user_error(exc)}")


def _budget_summary(data: dict) -> str:
    return (
        "💰 *Проверьте бюджет:*\n\n"
        f"Область: {data.get('scope')}\n"
        f"Сущность: {data.get('entity_id') or 'global'}\n"
        f"Ресурс: {data.get('resource_type')}\n"
        f"Лимит: {data.get('amount')} {_budget_unit(data)}\n"
        f"Период: {data.get('period')}\n"
    )
