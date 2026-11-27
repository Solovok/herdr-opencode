"""Russian user-facing error messages with a short recovery hint."""

from __future__ import annotations

import re
from typing import Optional

from .client import OrchestratorAPIError

GENERIC_HINT = (
    "Повторите действие. Если ошибка повторится — проверьте логи gateway "
    "и доступность оркестратора."
)


def _match(pattern: str, template: str, text: str) -> Optional[str]:
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        return None
    values = [group or "" for group in match.groups()]
    return template.format(*values)


def format_user_error(exc: BaseException, *, action: Optional[str] = None) -> str:
    """Translate a technical exception into Russian and add a fix hint."""
    text = str(exc).strip() or exc.__class__.__name__

    dirty_target = re.search(
        r"(?:Target working tree on|Working tree on) (\S+) is dirty",
        text,
        re.IGNORECASE,
    )
    if dirty_target:
        files = ""
        files_match = re.search(
            r"(?:first|dirty):\s*(.+)$", text, re.IGNORECASE | re.DOTALL
        )
        if files_match:
            files = f": {files_match.group(1).strip()}"
        return (
            f"В рабочей копии на {dirty_target.group(1)} есть незакоммиченные "
            f"изменения{files}. Закоммитьте или уберите их (git status) и "
            "повторите."
        )

    safe_point = re.search(
        r"Session is not at a safe point[:\s]*(.*)", text, re.IGNORECASE
    )
    if safe_point:
        reason = safe_point.group(1).strip()
        reason = re.sub(r"agent is still working", "агент ещё работает", reason)
        reason = re.sub(
            r"(\d+) pending permission\(s\)",
            r"\1 ожидающих разрешений",
            reason,
        )
        reason = re.sub(
            r"(\d+) pending form\(s\)", r"\1 ожидающих вопросов", reason
        )
        reason = re.sub(
            r"assistant message is still streaming",
            "ответ агента ещё формируется",
            reason,
        )
        reason = re.sub(
            r"session has no runtime", "у сессии нет среды выполнения", reason
        )
        return (
            f"Сессия ещё не в безопасной точке: {reason}. "
            "Дождитесь завершения хода или остановите её командой /stop "
            "и повторите."
        )

    if re.search(r"Source working tree is dirty", text, re.IGNORECASE):
        files = ""
        files_match = re.search(
            r"(?:first|dirty):\s*(.+)$", text, re.IGNORECASE | re.DOTALL
        )
        if files_match:
            files = f": {files_match.group(1).strip()}"
        return (
            "В исходной рабочей копии есть незакоммиченные изменения"
            f"{files}. Закоммитьте или уберите их (git status) и повторите."
        )

    rules = [
        (
            r"Source machine (\S+) is unreachable[^.]*\.",
            "Исходная машина {0} недоступна. Включите её, проверьте OpenCode "
            "и Tailscale, затем повторите перенос.",
        ),
        (
            r"Machine (\S+) is unreachable[^.]*\.",
            "Машина {0} недоступна. Включите её, проверьте OpenCode и "
            "помощник Herdr, затем повторите.",
        ),
        (
            r"Target working tree on (\S+) is dirty(?:[:\s]+(.*))?",
            "В рабочей копии на {0} есть незакоммиченные изменения{1}. "
            "Закоммитьте или уберите их (git status) и повторите.",
        ),
        (
            r"Source working tree is dirty(?:[:\s]+(.*))?",
            "В исходной рабочей копии есть незакоммиченные изменения{1}. "
            "Закоммитьте или уберите их (git status) и повторите.",
        ),
        (
            r"Working tree on (\S+) is dirty(?:[:\s]+(.*))?",
            "В рабочей копии на {0} есть незакоммиченные изменения{1}. "
            "Закоммитьте или уберите их (git status) и повторите.",
        ),
        (
            r"Session is not at a safe point[:\s]*(.*)",
            "Сессия ещё не в безопасной точке: {0}. Дождитесь завершения хода "
            "или остановите её командой /stop и повторите.",
        ),
        (
            r"Herdr helper .*failed",
            "Помощник Herdr вернул ошибку. Проверьте, что сервис запущен, "
            "токен верный и рабочая директория существует.",
        ),
        (
            r"OpenCode error",
            "OpenCode вернул ошибку. Проверьте среду выполнения на машине и "
            "повторите; если ошибка повторится — посмотрите логи.",
        ),
        (
            r"Path does not exist",
            "Указанный путь не существует. Проверьте рабочую директорию на "
            "машине и повторите.",
        ),
        (
            r"Target repository is at (\S+), source expects (\S+)",
            "Целевой репозиторий на коммите {0}, а нужен {1}. Выполните "
            "git fetch и checkout {1} на целевой машине, затем повторите.",
        ),
        (
            r"Working directory on (\S+) is not a git repository",
            "Рабочая директория на {0} не является git-репозиторием. "
            "Склонируйте проект или укажите корректный путь.",
        ),
        (
            r"Herdr helper is not configured on (\S+)",
            "Помощник Herdr на {0} не настроен. Запустите/настройте herdr-helper "
            "на этой машине и повторите.",
        ),
        (
            r"Herdr helper on (\S+) is unreachable",
            "Помощник Herdr на {0} недоступен. Проверьте, что сервис запущен, "
            "и повторите.",
        ),
        (
            r"Model (\S+) is not available on (\S+)",
            "Модель {0} недоступна на {1}. Выберите другую машину или "
            "включите/установите модель на целевой машине.",
        ),
        (
            r"Runtime session no longer exists on (\S+)",
            "Сессия среды выполнения больше не существует на {0}. "
            "Восстановите её из снимка истории или создайте новую сессию.",
        ),
        (
            r"No snapshot available for this session",
            "У сессии нет снимка истории. Сначала архивируйте её, чтобы "
            "создать переносимый снимок.",
        ),
        (
            r"Snapshot contains no messages to import",
            "В снимке нет сообщений для восстановления. Создайте новый снимок "
            "после появления сообщений.",
        ),
        (
            r"Snapshot secret vault entries are missing",
            "В хранилище секретов не хватает данных для этого снимка. "
            "Восстановите хранилище из бэкапа или создайте новый снимок.",
        ),
        (
            r"Cannot export runtime transcript",
            "Не удалось экспортировать транскрипт среды выполнения. Проверьте "
            "OpenCode на исходной машине и повторите.",
        ),
        (
            r"Cannot verify git state",
            "Не удалось проверить состояние git. Проверьте помощник Herdr и "
            "доступность рабочей директории.",
        ),
        (
            r"OpenCode request timed out",
            "OpenCode не ответил вовремя. Проверьте машину, VPN/Tailscale и "
            "повторите.",
        ),
        (
            r"OpenCode is unreachable",
            "OpenCode недоступен. Проверьте, что сервер OpenCode запущен на "
            "машине, и повторите.",
        ),
        (
            r"OpenCode rejected the runtime credential",
            "OpenCode отклонил учётные данные. Переавторизуйте среду "
            "выполнения на машине и повторите.",
        ),
        (
            r"Session has no runtime to (?:reopen|transfer)",
            "У сессии нет среды выполнения. Восстановите её из снимка истории "
            "или создайте новую сессию.",
        ),
        (
            r"Session has no working directory",
            "У сессии не указана рабочая директория. Задайте её и повторите.",
        ),
        (
            r"Target machine is the current owner",
            "Целевая машина уже является владельцем сессии. Выберите другую "
            "машину.",
        ),
        (
            r"Session (\S+) not found",
            "Сессия {0} не найдена. Обновите список и повторите.",
        ),
        (
            r"Machine (\S+) not found",
            "Машина {0} не найдена. Проверьте настройки машин и повторите.",
        ),
        (
            r"Project (\S+) not found",
            "Проект {0} не найден. Проверьте проекты и повторите.",
        ),
        (
            r"(?:API|Network) error after \d+ attempts|All connection attempts failed",
            "Нет связи с оркестратором. Проверьте, что он запущен и доступен "
            "по Tailscale, затем повторите.",
        ),
        (
            r"(?:Timed out|Timeout|Pool timeout)",
            "Операция не успела завершиться. Проверьте связь с машиной и "
            "повторите; если повторяется — проверьте логи.",
        ),
    ]

    for pattern, template in rules:
        result = _match(pattern, template, text)
        if result:
            return result

    if isinstance(exc, OrchestratorAPIError):
        if exc.status_code == 404:
            return (
                "Запись не найдена. Обновите список и повторите действие."
            )
        if exc.status_code in (502, 503, 504):
            return (
                "Оркестратор или среда выполнения временно недоступны. Проверьте "
                "машины и повторите через минуту."
            )

    if action:
        return f"Не удалось выполнить действие «{action}». {GENERIC_HINT}"
    return f"Не удалось выполнить операцию. {GENERIC_HINT}"
