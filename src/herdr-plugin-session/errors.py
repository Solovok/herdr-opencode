"""Russian error messages with a short recovery hint for the Herdr popup."""

from __future__ import annotations

import re
from typing import Optional

from api import ApiError

GENERIC_HINT = (
    "Повторите действие. Если ошибка повторится — проверьте доступность "
    "оркестратора и логи OpenCode."
)


def _files(text: str) -> str:
    match = re.search(r"(?:first|dirty):\s*(.+)$", text, re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    files = match.group(1).strip()
    return f": {files[:240]}" if files else ""


def _safe_point_reason(reason: str) -> str:
    replacements = [
        (r"agent is still working", "агент ещё работает"),
        (r"(\d+) pending permission\(s\)", r"\1 ожидающих разрешений"),
        (r"(\d+) pending form\(s\)", r"\1 ожидающих вопросов"),
        (r"assistant message is still streaming", "ответ агента ещё формируется"),
        (r"session has no runtime", "у сессии нет среды выполнения"),
    ]
    for pattern, replacement in replacements:
        reason = re.sub(pattern, replacement, reason, flags=re.IGNORECASE)
    return reason


def format_error(error: BaseException) -> str:
    text = str(error).strip() or error.__class__.__name__
    details = getattr(error, "details", {}) or {}

    if details.get("code") == "target_unreachable":
        target = details.get("target_machine_id") or "целевая машина"
        return (
            f"Целевая машина {target} недоступна. Включите её, проверьте "
            "OpenCode и помощник Herdr на этой машине, затем повторите."
        )

    target = re.search(
        r"(?:Target working tree on|Working tree on) (\S+) is dirty",
        text,
        re.IGNORECASE,
    )
    if target:
        return (
            f"В рабочей копии на {target.group(1)} есть незакоммиченные "
            f"изменения{_files(text)}. Закоммитьте или уберите их (git status) "
            "и повторите."
        )

    if re.search(r"Source working tree is dirty", text, re.IGNORECASE):
        return (
            "В исходной рабочей копии есть незакоммиченные изменения"
            f"{_files(text)}. Закоммитьте или уберите их (git status) и повторите."
        )

    if re.search(r"Working tree is dirty", text, re.IGNORECASE):
        return (
            "В рабочей копии есть незакоммиченные изменения"
            f"{_files(text)}. Закоммитьте или уберите их (git status) и повторите."
        )

    safe_point = re.search(
        r"Session is not at a safe point[:\s]*(.*)", text, re.IGNORECASE
    )
    if safe_point:
        return (
            f"Сессия ещё не в безопасной точке: "
            f"{_safe_point_reason(safe_point.group(1).strip())}. "
            "Дождитесь завершения хода или остановите её командой /stop и "
            "повторите."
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
            r"Target repository is at (\S+), .*?expects (\S+)",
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
            "Помощник Herdr на {0} не настроен. Запустите и настройте "
            "herdr-helper на этой машине, затем повторите.",
        ),
        (
            r"Model (\S+) is not available on (\S+)",
            "Модель {0} недоступна на {1}. Выберите другую машину или "
            "включите/установите модель на целевой машине.",
        ),
        (
            r"Runtime session no longer exists on (\S+)",
            "Сессия среды выполнения больше не существует на {0}. "
            "Восстановите её из истории или создайте новую сессию.",
        ),
        (
            r"No snapshot available for this session",
            "У сессии нет снимка истории. Сначала архивируйте её, чтобы "
            "создать переносимый снимок.",
        ),
        (
            r"Snapshot contains no messages",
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
            "У сессии нет среды выполнения. Восстановите её из истории или "
            "создайте новую сессию.",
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
            r"Herdr helper (?!POST /git/sync).*failed",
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
            r"Target working tree has local changes not present in commit (\S+):\s*([\s\S]*?)\.\s*Commit or stash",
            "На целевой машине есть локальные изменения, которых нет в коммите "
            "{0}: {1}. Закоммитьте или уберите их и повторите.",
        ),
        (
            r"Commit (\S+) is not available on origin",
            "Коммит {0} не отправлен в origin. Сделайте git push на исходной "
            "машине или проверьте SSH-доступ между машинами и повторите.",
        ),
        (
            r"Cannot fetch commit (\S+) from source",
            "Не удалось получить коммит {0} с исходной машины по SSH. "
            "Проверьте SSH-доступ между машинами и повторите.",
        ),
        (
            r"Target has (\d+) local commit\(s\) not present in (\S+)",
            "На целевой машине есть {0} локальных коммитов, которых нет в {1}. "
            "Сначала приведите git в порядок (fetch/rebase) и повторите.",
        ),
        (
            r"Cannot fetch origin",
            "Не удалось обновить git на целевой машине из origin. Проверьте "
            "доступ к remote и повторите.",
        ),
        (
            r"Repository has no origin remote",
            "У репозитория на целевой машине нет origin. Добавьте remote или "
            "выполните checkout нужного коммита вручную.",
        ),
        (
            r"Not a git repository:\s*(\S+)",
            "Рабочая директория {0} не является git-репозиторием. Склонируйте "
            "проект или восстановите .git и повторите.",
        ),
    ]
    for pattern, template in rules:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            values = [group or "" for group in match.groups()]
            return template.format(*values)

    return (
        "Не удалось выполнить действие.\n\n"
        f"Техническая ошибка: {text}\n\n"
        f"{GENERIC_HINT}"
    )
