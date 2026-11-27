"""Herdr plugin popup: session status, transfer, history and archive."""

from __future__ import annotations

import curses
import json
import locale
import os
import uuid

from api import ApiError, HerdrApi, load_config
from errors import format_error
from format import (
    deferred_label,
    format_date,
    machine_name,
    project_name,
    short_id,
    status_label,
)
from ui import UI


def context_pane_id() -> str | None:
    raw = os.environ.get("HERDR_PLUGIN_CONTEXT_JSON")
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if isinstance(data, dict):
            for key in ("focused_pane_id", "pane_id"):
                if data.get(key):
                    return str(data[key])
    return os.environ.get("HERDR_PANE_ID")


def new_request_id() -> str:
    return str(uuid.uuid4())


def session_options(session: dict, projects: list[dict], machines: list[dict]) -> list[dict]:
    title = f"{project_name(projects, session.get('project_id'))} · {short_id(session.get('id'))}"
    description = " · ".join(
        [
            status_label(session.get("status")),
            machine_name(machines, session.get("owner_machine_id")),
            f"generation {session.get('generation', 1)}",
        ]
    )
    return [
        {"title": "Статус сессии", "value": "status", "description": description},
        {
            "title": "Перенести на машину…",
            "value": "transfer",
            "description": "Живой перенос; offline предложит архивировать или отложить",
        },
        {
            "title": "Перенести, когда включится…",
            "value": "defer",
            "description": "Snapshot сейчас, восстановление при появлении машины",
        },
        {
            "title": "История сессий",
            "value": "history",
            "description": "Восстановить архивную сессию из snapshot",
        },
        {
            "title": "Отложенное восстановление",
            "value": "pending",
            "description": "Повторить или отменить ожидающий перенос",
        },
        {
            "title": "Архивировать сессию…",
            "value": "archive",
            "description": "Snapshot и закрытие pane (двойное подтверждение)",
        },
        {"title": "Закрыть меню", "value": "exit"},
    ]


def choose_machine(
    ui: UI,
    machines: list[dict],
    session: dict | None,
    *,
    exclude_owner: bool = True,
    title: str = "Куда перенести?",
) -> str | None:
    candidates = [
        machine
        for machine in machines
        if machine.get("runtime_configured") is not False
        and (
            not exclude_owner
            or not session
            or machine.get("id") != session.get("owner_machine_id")
        )
    ]
    if not candidates:
        ui.alert("Herdr", "Нет другой машины с настроенным runtime.")
        return None
    options = [
        {
            "title": machine.get("name") or machine.get("id"),
            "value": machine.get("id"),
            "description": " · ".join(
                [
                    str(machine.get("id")),
                    "online" if machine.get("online_status") else "offline",
                ]
            ),
        }
        for machine in candidates
    ]
    return ui.select(title, options)


def status_screen(ui: UI, api: HerdrApi, session: dict, projects: list[dict], machines: list[dict]) -> None:
    try:
        intent = api.deferred(session["id"])
    except ApiError as error:
        if error.status == 404:
            intent = None
        else:
            ui.alert("Herdr: ошибка", format_error(error))
            return
    lines = [
        f"Проект: {project_name(projects, session.get('project_id'))}",
        f"Логическая сессия: {session.get('id')}",
        f"OpenCode: {session.get('runtime_session_id') or '—'}",
        f"Статус: {status_label(session.get('status'))}",
        f"Машина: {machine_name(machines, session.get('owner_machine_id'))}",
        f"Generation: {session.get('generation', 1)}",
        f"Pane: {session.get('herdr_pane_id') or '—'}",
        f"Рабочая папка: {session.get('working_dir') or '—'}",
        f"Отложенный перенос: {deferred_label(intent)}",
    ]
    if intent and intent.get("last_error"):
        lines.append(f"Последняя ошибка: {intent['last_error']}")
    ui.alert("Herdr: статус", "\n".join(lines))


def offline_screen(
    ui: UI,
    api: HerdrApi,
    config: dict,
    session: dict,
    machines: list[dict],
    target: str,
) -> str:
    choice = ui.select(
        f"⚠️ {target} недоступен",
        [
            {
                "title": "📦 Архивировать",
                "value": "archive",
                "description": "Снять snapshot и убрать сессию из активных",
            },
            {
                "title": "⏳ Перенести, когда включится",
                "value": "defer",
                "description": "Сохранить в историю и восстановить автоматически",
            },
            {"title": "❌ Отмена", "value": "cancel"},
        ],
    )
    if choice == "archive":
        return archive_screen(ui, api, session)
    if choice == "defer":
        return defer_screen(ui, api, config, session, machines, target)
    return "stay"


def transfer_screen(ui: UI, api: HerdrApi, config: dict, session: dict, machines: list[dict]) -> str:
    target = choose_machine(ui, machines, session)
    if not target:
        return "stay"
    if not ui.confirm(
        "Перенести сессию?",
        f"Сессия {short_id(session['id'])} переедет на {target}.\n\n"
        "Текущая pane закроется. История и snapshot сохранятся.",
        "Перенести",
        "Отмена",
    ):
        return "stay"
    try:
        api.transfer(session["id"], target, new_request_id())
    except ApiError as error:
        if error.code == "target_unreachable":
            return offline_screen(ui, api, config, session, machines, target)
        ui.alert("Herdr: ошибка", format_error(error))
        return "stay"
    ui.alert("Herdr", f"Сессия перенесена на {target}.")
    return "close"


def defer_screen(
    ui: UI,
    api: HerdrApi,
    config: dict,
    session: dict,
    machines: list[dict],
    target: str | None = None,
) -> str:
    target = target or choose_machine(ui, machines, session)
    if not target:
        return "stay"
    if not ui.confirm(
        "Отложить перенос?",
        f"Сохранить сессию {short_id(session['id'])} в историю и восстановить "
        f"на {target}, когда он включится?",
        "Сохранить",
        "Отмена",
    ):
        return "stay"
    try:
        result = api.defer_transfer(
            session["id"],
            target,
            new_request_id(),
            auto_restore=bool(config.get("auto_restore", True)),
            working_dir=session.get("working_dir"),
        )
    except ApiError as error:
        ui.alert("Herdr: ошибка", format_error(error))
        return "stay"
    intent = (result or {}).get("deferred_restore") or {}
    auto = "вручную" if intent.get("auto_restore") is False else "автоматически"
    ui.alert(
        "Herdr",
        f"Сессия в истории. Восстановлю {auto}, когда {target} включится.",
    )
    return "close"


def history_screen(ui: UI, api: HerdrApi) -> None:
    try:
        sessions = api.sessions(include_archived=True)
        projects = api.projects()
        machines = api.machines()
    except ApiError as error:
        ui.alert("Herdr: ошибка", format_error(error))
        return
    archived = [session for session in sessions if session.get("archived_at")]
    if not archived:
        ui.alert("История сессий", "История пуста.")
        return
    options = [
        {
            "title": f"{project_name(projects, session.get('project_id'))} · {short_id(session.get('id'))}",
            "value": session.get("id"),
            "description": " · ".join(
                [
                    machine_name(machines, session.get("owner_machine_id")),
                    format_date(session.get("archived_at")),
                    f"generation {session.get('generation', 1)}",
                ]
            ),
        }
        for session in archived
    ]
    session_id = ui.select(
        f"История сессий ({len(archived)})",
        options,
        hint="Поиск по проекту или id",
    )
    if not session_id:
        return
    target = choose_machine(
        ui, machines, None, exclude_owner=False, title="Куда восстановить?"
    )
    if not target:
        return
    if not ui.confirm(
        "Восстановить сессию?",
        f"Сессия {short_id(session_id)} будет импортирована на {target} "
        "из последнего snapshot.",
        "Восстановить",
        "Отмена",
    ):
        return
    try:
        api.activate(session_id, target, new_request_id())
    except ApiError as error:
        if error.code == "target_unreachable":
            ui.alert(
                "Машина недоступна",
                f"{target} сейчас недоступен. Выберите другую машину или "
                "повторите восстановление позже из истории.",
            )
            return
        ui.alert("Herdr: ошибка", format_error(error))
        return
    ui.alert("Herdr", f"Восстановление запущено на {target}.")


def pending_screen(ui: UI, api: HerdrApi, session: dict) -> None:
    try:
        intent = api.deferred(session["id"])
    except ApiError as error:
        if error.status == 404:
            ui.alert("Отложенное восстановление", "У этой сессии нет отложенного переноса.")
        else:
            ui.alert("Herdr: ошибка", format_error(error))
        return
    details = [
        f"Состояние: {intent.get('state')}",
        f"Цель: {intent.get('target_machine_id')}",
        f"Попыток: {intent.get('attempts', 0)}",
        f"Авто: {'да' if intent.get('auto_restore') else 'нет'}",
    ]
    if intent.get("last_error"):
        details.append(f"Ошибка: {intent['last_error']}")
    choice = ui.select(
        "Отложенное восстановление",
        [
            {
                "title": "Повторить сейчас",
                "value": "retry",
                "description": " · ".join(details),
            },
            {
                "title": "Отменить",
                "value": "cancel",
                "description": "Сессия останется в истории",
            },
            {"title": "Закрыть", "value": "close"},
        ],
    )
    try:
        if choice == "retry":
            api.retry_deferred(session["id"])
            ui.alert("Herdr", "Повторная попытка поставлена в очередь.")
        elif choice == "cancel":
            api.cancel_deferred(session["id"])
            ui.alert("Herdr", "Отложенное восстановление отменено.")
    except ApiError as error:
        ui.alert("Herdr: ошибка", format_error(error))


def archive_screen(ui: UI, api: HerdrApi, session: dict) -> str:
    if not ui.confirm(
        "Архивировать сессию?",
        "Будет снят snapshot, сессия уйдёт из активных, текущая pane закроется.",
        "Продолжить",
        "Отмена",
    ):
        return "stay"
    if not ui.confirm(
        "Точно архивировать?",
        "Это закроет текущий TUI. Данные и история сохранятся, сессию можно "
        "будет восстановить из истории.",
        "Да, архивировать",
        "Нет",
    ):
        return "stay"
    try:
        api.archive(session["id"])
    except ApiError as error:
        ui.alert("Herdr: ошибка", format_error(error))
        return "stay"
    ui.alert("Herdr", "Сессия отправлена в историю.")
    return "close"


def run(stdscr, api: HerdrApi, config: dict, pane_id: str | None) -> None:
    ui = UI(stdscr)
    if not pane_id:
        ui.alert(
            "Herdr",
            "Не удалось определить pane. Откройте меню из панели с сессией.",
        )
        return
    try:
        session = api.by_pane(pane_id, config.get("machine_id"))
    except ApiError as error:
        if error.status == 404:
            ui.alert(
                "Herdr",
                "Эта pane ещё не привязана к сессии Herdr.\n\n"
                "Отправьте сообщение в OpenCode и повторите — pane_sync "
                "импортирует сессию в течение нескольких секунд.",
            )
        else:
            ui.alert("Herdr: ошибка", format_error(error))
        return
    try:
        projects = api.projects()
        machines = api.machines()
    except ApiError as error:
        ui.alert("Herdr: ошибка", format_error(error))
        return

    while True:
        choice = ui.select(
            "Herdr: сессия",
            session_options(session, projects, machines),
            hint=f"{project_name(projects, session.get('project_id'))} · "
            f"{short_id(session.get('id'))} · "
            f"{status_label(session.get('status'))}",
        )
        if choice is None or choice == "exit":
            return
        if choice == "status":
            status_screen(ui, api, session, projects, machines)
        elif choice == "transfer":
            if transfer_screen(ui, api, config, session, machines) == "close":
                return
        elif choice == "defer":
            if defer_screen(ui, api, config, session, machines) == "close":
                return
        elif choice == "history":
            history_screen(ui, api)
        elif choice == "pending":
            pending_screen(ui, api, session)
        elif choice == "archive":
            if archive_screen(ui, api, session) == "close":
                return


def main() -> None:
    locale.setlocale(locale.LC_ALL, "")
    config = load_config()
    api = HerdrApi(
        config.get("orchestrator_url"),
        timeout=float(config.get("timeout_seconds", 15)),
    )
    try:
        curses.wrapper(run, api, config, context_pane_id())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
