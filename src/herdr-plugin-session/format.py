"""Russian labels shared by the Herdr popup."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

STATUS_LABELS = {
    "created": "создана",
    "starting": "запускается",
    "running": "работает",
    "ready": "готова",
    "waiting_user": "ждёт пользователя",
    "waiting_permission": "ждёт разрешения",
    "paused": "на паузе",
    "completed": "завершена",
    "failed": "ошибка",
    "cancelled": "отменена",
}


def status_label(status: Optional[str]) -> str:
    if not status:
        return "—"
    return STATUS_LABELS.get(status, str(status))


def short_id(value: Optional[str], length: int = 6) -> str:
    if not value:
        return "—"
    return value if len(value) <= length else value[-length:]


def machine_name(machines: list[dict], machine_id: Optional[str]) -> str:
    if not machine_id:
        return "—"
    for machine in machines:
        if machine.get("id") == machine_id:
            return machine.get("name") or machine_id
    return machine_id


def project_name(projects: list[dict], project_id: Optional[str]) -> str:
    if not project_id:
        return "—"
    for project in projects:
        if project.get("id") == project_id:
            return project.get("name") or project_id
    return project_id


def format_date(value: Optional[str]) -> str:
    if not value:
        return "—"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return parsed.strftime("%d.%m.%Y %H:%M")


def deferred_label(intent: Optional[dict]) -> str:
    if not intent:
        return "нет"
    attempts = intent.get("attempts") or 0
    auto = "вручную" if intent.get("auto_restore") is False else "авто"
    suffix = f", попыток: {attempts}" if attempts else ""
    return f"{intent.get('state', '—')} · {auto}{suffix}"
