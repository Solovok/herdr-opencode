"""Card templates and formatters for Telegram messages."""

from datetime import datetime
from typing import Any, Optional

from ..client.models import (
    BudgetResponse,
    BudgetStatusResponse,
    MachineResponse,
    PermissionResponse,
    ProjectResponse,
    SessionMessageResponse,
    SessionResponse,
    SessionStatus,
    UsageSummaryResponse,
    UsageRecordResponse,
)


def format_datetime(dt: Optional[datetime], fmt: str = "%d.%m.%Y %H:%M") -> str:
    """Format datetime in the configured user timezone."""
    if dt is None:
        return "не указано"
    from ..preferences import to_local

    return to_local(dt).strftime(fmt)


def format_money(amount: Optional[float], currency: str = "USD") -> str:
    """Format money amount. Unknown is em dash; zero is a real value."""
    if amount is None:
        return "—"

    symbol = {"USD": "$", "EUR": "€", "RUB": "₽"}.get(currency or "USD", currency or "USD")
    if amount != 0 and abs(amount) < 0.01:
        return f"{symbol}{amount:.4f}"
    if amount != 0 and abs(amount) < 1:
        return f"{symbol}{amount:.3f}"
    return f"{symbol}{amount:.2f}"


def truncate(text: str, limit: int = 3500) -> str:
    """Keep Telegram messages below the 4096-character limit."""
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def format_tokens(count: Optional[int]) -> str:
    """Format token count.

    Args:
        count: Token count

    Returns:
        Formatted string (e.g. "123K" or "1.2M")
    """
    if count is None or count == 0:
        return "—"

    if count < 1_000:
        return str(count)
    elif count < 1_000_000:
        return f"{count / 1_000:.1f}K"
    else:
        return f"{count / 1_000_000:.1f}M"


def format_percentage(value: float, total: float) -> str:
    """Format percentage.

    Args:
        value: Current value
        total: Total value

    Returns:
        Formatted string (e.g. "45.2%")
    """
    if total == 0:
        return "0%"
    return f"{(value / total * 100):.1f}%"


_STATUS_LABELS = {
    SessionStatus.CREATED: "создана",
    SessionStatus.READY: "готова",
    SessionStatus.RUNNING: "работает",
    SessionStatus.WAITING_USER: "ждёт ответа",
    SessionStatus.WAITING_PERMISSION: "ждёт разрешения",
    SessionStatus.PAUSED: "на паузе",
    SessionStatus.COMPLETED: "завершена",
    SessionStatus.FAILED: "ошибка",
    SessionStatus.CANCELLED: "отменена",
    SessionStatus.TRANSFER_PREPARING: "подготовка переноса",
    SessionStatus.TRANSFER_VALIDATING: "проверка переноса",
    SessionStatus.TRANSFER_COMMITTED: "перенос выполнен",
}

_PERMISSION_ACTION_LABELS = {
    "shell": "команда в shell",
    "write": "запись файла",
    "edit": "изменение файла",
    "read": "чтение файла",
    "grep": "поиск по файлам",
    "list": "просмотр каталога",
    "unknown": "неизвестное действие",
}


def status_label(status: SessionStatus) -> str:
    """Russian human-readable session status."""
    return _STATUS_LABELS.get(status, str(getattr(status, "value", status)))


def permission_action_label(action: Optional[str]) -> str:
    """Russian human-readable permission action."""
    if not action:
        return _PERMISSION_ACTION_LABELS["unknown"]
    return _PERMISSION_ACTION_LABELS.get(action, action)


def status_icon(status: SessionStatus) -> str:
    """Get icon for session status.

    Args:
        status: Session status

    Returns:
        Emoji icon
    """
    icons = {
        SessionStatus.CREATED: "⚪",
        SessionStatus.READY: "🔵",
        SessionStatus.RUNNING: "🟢",
        SessionStatus.WAITING_USER: "🟡",
        SessionStatus.WAITING_PERMISSION: "🟠",
        SessionStatus.PAUSED: "⏸",
        SessionStatus.COMPLETED: "✅",
        SessionStatus.FAILED: "❌",
        SessionStatus.CANCELLED: "🚫",
        SessionStatus.TRANSFER_PREPARING: "📦",
        SessionStatus.TRANSFER_VALIDATING: "🔍",
        SessionStatus.TRANSFER_COMMITTED: "✈️",
    }
    return icons.get(status, "⚪")


def create_system_status_card(
    machines: list[MachineResponse],
    sessions: list[SessionResponse],
) -> str:
    """Create system status card text.

    Args:
        machines: List of machines
        sessions: List of sessions

    Returns:
        Formatted markdown text
    """
    machines_online = sum(1 for m in machines if m.online_status)
    active_sessions = sum(
        1 for s in sessions
        if s.status in [SessionStatus.RUNNING, SessionStatus.WAITING_USER, SessionStatus.WAITING_PERMISSION]
    )
    waiting_sessions = sum(
        1 for s in sessions
        if s.status in [SessionStatus.WAITING_USER, SessionStatus.WAITING_PERMISSION]
    )

    text = (
        "📊 *Статус системы*\n\n"
        f"🖥 Машины: {machines_online}/{len(machines)} онлайн\n"
        f"⚡ Активных сессий: {active_sessions}\n"
        f"⏸ Ожидают действия: {waiting_sessions}\n"
    )

    # Current running session
    running = [s for s in sessions if s.status == SessionStatus.RUNNING]
    if running:
        session = running[0]
        machine = next((m for m in machines if m.id == session.owner_machine_id), None)
        machine_name = machine.name if machine else session.owner_machine_id

        text += (
            f"\n*Текущая сессия ({machine_name}):*\n"
            f"• Проект: `{session.project_id}`\n"
            f"• Модель: `{session.model_id or 'не указана'}`\n"
            f"• Статус: {status_icon(session.status)} {status_label(session.status)}\n"
        )

    text += f"\n_Обновлено: {datetime.now().strftime('%H:%M:%S')}_"

    return text


def create_session_card(
    session: SessionResponse,
    machine: Optional[MachineResponse] = None,
    project: Optional[ProjectResponse] = None,
) -> str:
    """Create session details card text.

    Args:
        session: Session
        machine: Machine (optional)
        project: Project (optional)

    Returns:
        Formatted markdown text
    """
    machine_name = machine.name if machine else session.owner_machine_id
    project_name = project.name if project else session.project_id

    text = (
        f"📋 *Сессия* `{session.id}`\n\n"
        f"🖥 Машина: {machine_name}\n"
        f"📁 Проект: {project_name}\n"
        f"📂 Папка: `{session.working_dir or 'не указана'}`\n"
        f"🤖 Модель: `{session.model_id or 'не указана'}`\n"
        f"📊 Статус: {status_icon(session.status)} {status_label(session.status)}\n"
        f"🔢 Поколение lease: {session.lease_epoch}\n"
        f"\n"
        f"🕐 Создана: {format_datetime(session.created_at)}\n"
        f"💓 Последний сигнал активности: {format_datetime(session.last_heartbeat_at)}\n"
    )

    if session.backend_id:
        text += f"🔌 Бэкенд: `{session.backend_id}`\n"

    if session.provider_id:
        text += f"🏢 Провайдер: `{session.provider_id}`\n"

    if session.account_id:
        text += f"👤 Аккаунт: `{session.account_id}`\n"

    if session.herdr_pane_id:
        text += f"🪟 Панель Herdr: `{session.herdr_pane_id}`\n"

    return text


def create_machine_card(machine: MachineResponse, sessions: list[SessionResponse]) -> str:
    """Create machine details card text.

    Args:
        machine: Machine
        sessions: Sessions on this machine

    Returns:
        Formatted markdown text
    """
    status_icon_str = "🟢" if machine.online_status else "🔴"
    status_text = "онлайн" if machine.online_status else "оффлайн"

    text = (
        f"🖥 *Машина* `{machine.id}`\n\n"
        f"📛 Имя: {machine.name}\n"
        f"📊 Статус: {status_icon_str} {status_text}\n"
        f"💻 Платформа: {machine.platform or 'не указана'}\n"
        f"🔧 Среда выполнения: {'✓' if machine.runtime_configured else '✗'} · "
        f"помощник Herdr: {'✓' if machine.helper_configured else '✗'}\n"
        f"🕐 Создана: {format_datetime(machine.created_at)}\n"
        f"💓 Последний раз онлайн: {format_datetime(machine.last_seen_at)}\n"
        f"\n"
        f"⚡ Сессий на машине: {len(sessions)}\n"
    )

    # Show active sessions
    active = [s for s in sessions if s.status in [SessionStatus.RUNNING, SessionStatus.WAITING_USER]]
    if active:
        text += "\n*Активные сессии:*\n"
        for s in active[:3]:  # First 3
            text += (
                f"• {status_icon(s.status)} `{s.project_id}` "
                f"({status_label(s.status)})\n"
            )

    return text


def create_budget_card(
    budget: BudgetResponse,
    status: Optional[BudgetStatusResponse] = None,
) -> str:
    """Create budget card text."""
    resource_icons = {"cost": "💰", "tokens": "🔢", "requests": "📊"}
    icon = resource_icons.get(budget.resource_type, "📊")

    if status:
        percent_used = status.percent_used
        spent = status.spent_amount
        remaining = status.remaining_amount
    else:
        percent_used = 0
        spent = 0.0
        remaining = budget.limit_amount

    filled = max(0, min(10, int(percent_used / 10)))
    bar = "▓" * filled + "░" * (10 - filled)

    if percent_used >= budget.hard_threshold_percent:
        warning = "🔴 жёсткий порог"
    elif percent_used >= budget.soft_threshold_percent:
        warning = "⚠️ мягкий порог"
    else:
        warning = "✅ в норме"

    entity = (
        budget.project_id
        or budget.session_id
        or budget.account_id
        or budget.provider_id
        or budget.model_id
        or "global"
    )
    text = (
        f"{icon} *Бюджет* `{budget.name}`\n\n"
        f"📋 Тип: {budget.budget_type}\n"
        f"🎯 Ресурс: {budget.resource_type}\n"
        f"🆔 Область: `{entity}`\n"
        f"⏰ Период: {budget.period}\n\n"
        f"*Использование:*\n"
        f"{bar} {percent_used}%\n"
        f"{format_money(spent, budget.currency or 'USD')} / "
        f"{format_money(budget.limit_amount, budget.currency or 'USD')}\n"
        f"Остаток: {format_money(remaining, budget.currency or 'USD')}\n\n"
        f"⚙️ Пороги: {budget.soft_threshold_percent}% / {budget.hard_threshold_percent}%\n"
        f"📊 Статус: {warning}\n"
        f"🕐 Создан: {format_datetime(budget.created_at)}\n"
    )
    return text


def create_usage_summary_card(
    summary: UsageSummaryResponse, period: str = "сегодня"
) -> str:
    """Create usage summary card text."""
    if summary.total_requests == 0 and not summary.by_provider:
        return f"💰 *Расходы {period}*\n\nНет данных"

    total_cost = summary.total_cost or 0.0
    text = (
        f"💰 *Расходы {period}*\n\n"
        f"Всего: {format_money(total_cost, summary.currency or 'USD')}\n"
        f"Токенов: {format_tokens(summary.total_tokens)}\n"
        f"Запросов: {summary.total_requests}\n"
    )

    if summary.by_provider:
        text += "\n*По провайдерам:*\n"
        for provider, data in sorted(
            summary.by_provider.items(),
            key=lambda item: (item[1] or {}).get("cost", 0) if isinstance(item[1], dict) else 0,
            reverse=True,
        )[:5]:
            if not isinstance(data, dict):
                continue
            cost = float(data.get("cost") or 0)
            percent = format_percentage(cost, total_cost) if total_cost else "—"
            bar_len = int(cost / total_cost * 10) if total_cost else 0
            bar = "▓" * bar_len + "░" * (10 - bar_len)
            text += f"{bar} {provider}: {format_money(cost, summary.currency or 'USD')} ({percent})\n"

    if summary.by_model:
        text += "\n*По моделям:*\n"
        for model, data in sorted(
            summary.by_model.items(),
            key=lambda item: (item[1] or {}).get("cost", 0) if isinstance(item[1], dict) else 0,
            reverse=True,
        )[:5]:
            if not isinstance(data, dict):
                continue
            cost = float(data.get("cost") or 0)
            text += f"• {model}: {format_money(cost, summary.currency or 'USD')}\n"

    return truncate(text)


def create_messages_card(
    session: SessionResponse,
    messages: list[SessionMessageResponse],
    limit: int = 6,
) -> str:
    """Render the latest messages of a session."""
    if not messages:
        return f"💬 *Сообщения* `{session.id}`\n\nСообщений пока нет"

    labels = {"user": "👤", "assistant": "🤖", "system": "⚙️"}
    text = f"💬 *Последние сообщения* `{session.id}`\n\n"
    for message in messages[-limit:]:
        label = labels.get(message.role, "•")
        body = (message.text or "").strip() or "(пусто)"
        text += f"{label} *{message.role}* · {format_datetime(message.created_at, '%H:%M:%S')}\n{body}\n\n"
    return truncate(text)


def create_permission_card(
    session: SessionResponse, permission: PermissionResponse
) -> str:
    """Render a pending permission request."""
    resources = "\n".join(f"• `{item}`" for item in (permission.resources or []))
    expires = format_datetime(permission.expires_at) if permission.expires_at else "—"
    return truncate(
        f"🔐 *Требуется разрешение*\n\n"
        f"Сессия: `{session.id}`\n"
        f"Проект: `{session.project_id}`\n"
        f"Действие: *{permission_action_label(permission.action)}*\n\n"
        f"*Ресурсы:*\n{resources or '—'}\n\n"
        f"ID запроса: `{permission.runtime_permission_id}`\n"
        f"Истекает: {expires}"
    )


def field_accepts_text(field: dict[str, Any]) -> bool:
    """Whether a form field can be answered with a free-text message.

    OpenCode marks option fields with ``custom: true`` when the user may type
    their own value.  A plain string field without options is also a text
    input in the original TUI.
    """
    if not isinstance(field, dict):
        return False
    kind = field.get("type")
    options = field.get("options") or []
    if kind == "multiselect":
        return bool(field.get("custom"))
    if kind == "string":
        return bool(field.get("custom")) or not options
    if kind in ("number", "integer") and not options:
        return True
    return False


def create_form_card(session: SessionResponse, form: dict[str, Any]) -> str:
    """Render an agent question/form for a forum topic."""
    fields = form.get("fields") or []
    title = form.get("title") or "Вопрос"
    parts = [
        "❓ *Вопрос от агента*",
        "",
        f"_{title}_",
    ]
    form_description = form.get("description")
    if form_description:
        parts.extend(["", form_description])

    for field in fields:
        if not isinstance(field, dict):
            parts.extend(["", str(field)])
            continue
        field_title = field.get("title") or field.get("key") or "Вопрос"
        parts.extend(["", f"**{field_title}**"])
        description = field.get("description")
        if description:
            parts.extend(["", str(description)])
        options = field.get("options") or []
        if options:
            parts.extend(["", "**Варианты:**"])
            for option in options[:8]:
                if not isinstance(option, dict):
                    continue
                label = option.get("label") or option.get("value") or "—"
                option_description = option.get("description")
                if option_description:
                    parts.extend(["", f"**{label}** — {option_description}"])
                else:
                    parts.extend(["", f"**{label}**"])
        if field_accepts_text(field):
            label = "Свой ответ" if options else "Введите ответ"
            parts.extend(
                [
                    "",
                    f"✍️ **{label}** — нажмите кнопку ниже и отправьте текст сообщением.",
                ]
            )
    return truncate("\n".join(parts))


def create_form_field_card(
    session: SessionResponse,
    form: dict[str, Any],
    field: dict[str, Any],
    index: int,
    total: int,
) -> str:
    """Render one multi-field question as a separate topic message."""
    single = dict(form)
    single["fields"] = [field]
    single["description"] = form.get("description") if index == 0 else None
    text = create_form_card(session, single)
    return text.replace(
        "❓ *Вопрос от агента*",
        f"❓ *Вопрос от агента* · {index + 1}/{total}",
        1,
    )


def create_usage_chart(summary: UsageSummaryResponse, days: int = 7) -> str:
    """Render a compact ASCII usage chart (rich charts belong to Web UI)."""
    from datetime import date, timedelta

    by_day = summary.by_day or {}
    if not by_day:
        return ""

    parsed: dict[date, float] = {}
    for day, data in by_day.items():
        try:
            parsed[date.fromisoformat(day)] = float((data or {}).get("cost") or 0)
        except (ValueError, TypeError):
            continue
    if not parsed:
        return ""

    today = date.today()
    start = today - timedelta(days=days - 1)
    max_cost = max(parsed.values()) or 1.0
    lines = ["📈 *Расходы по дням (ASCII):*"]
    for offset in range(days):
        day = start + timedelta(days=offset)
        cost = parsed.get(day, 0.0)
        filled = max(0, min(10, int(cost / max_cost * 10)))
        bar = "#" * filled + "-" * (10 - filled)
        lines.append(f"{day.strftime('%m-%d')} {bar} {format_money(cost)}")
    return "\n".join(lines)
