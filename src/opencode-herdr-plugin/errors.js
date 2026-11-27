/** Russian error messages and line wrapping for OpenCode TUI dialogs. */

const GENERIC_HINT =
  "Повторите действие. Если ошибка повторится — проверьте доступность " +
  "оркестратора и логи OpenCode."

export function wrapMessage(text, width = 72) {
  const out = []
  for (const line of String(text ?? "").split(/\r?\n/)) {
    if (!line.trim()) {
      out.push("")
      continue
    }
    let current = ""
    for (const word of line.trim().split(/\s+/)) {
      if (!current) {
        current = word
      } else if (current.length + 1 + word.length <= width) {
        current += ` ${word}`
      } else {
        out.push(current)
        current = word
      }
    }
    if (current) out.push(current)
  }
  return out.join("\n")
}

function fileSuffix(text) {
  const match = text.match(/(?:first|dirty):\s*([\s\S]+)$/i)
  if (!match) return ""
  const files = match[1].trim()
  return files ? `: ${files.slice(0, 240)}` : ""
}

function safePointReason(reason) {
  return reason
    .replace(/agent is still working/gi, "агент ещё работает")
    .replace(
      /(\d+) pending permission\(s\)/gi,
      "$1 ожидающих разрешений",
    )
    .replace(/(\d+) pending form\(s\)/gi, "$1 ожидающих вопросов")
    .replace(
      /assistant message is still streaming/gi,
      "ответ агента ещё формируется",
    )
    .replace(/session has no runtime/gi, "у сессии нет среды выполнения")
}

function match(text, pattern) {
  return text.match(pattern)
}

export function formatHerdrError(error) {
  const text = String(error?.message || error || "").trim()
  const details = error?.details || {}

  if (details.code === "target_unreachable") {
    const target = details.target_machine_id || "целевая машина"
    return (
      `Целевая машина ${target} недоступна. Включите её, проверьте OpenCode ` +
      "и помощник Herdr на этой машине, затем повторите."
    )
  }

  const targetDirty = match(
    text,
    /(?:Target working tree on|Working tree on) (\S+) is dirty/i,
  )
  if (targetDirty) {
    return (
      `В рабочей копии на ${targetDirty[1]} есть незакоммиченные изменения` +
      `${fileSuffix(text)}. Закоммитьте или уберите их (git status) и повторите.`
    )
  }

  if (/Source working tree is dirty/i.test(text)) {
    return (
      "В исходной рабочей копии есть незакоммиченные изменения" +
      `${fileSuffix(text)}. Закоммитьте или уберите их (git status) и повторите.`
    )
  }

  if (/Working tree is dirty/i.test(text)) {
    return (
      "В рабочей копии есть незакоммиченные изменения" +
      `${fileSuffix(text)}. Закоммитьте или уберите их (git status) и повторите.`
    )
  }

  const safePoint = match(
    text,
    /Session is not at a safe point[:\s]*(.*)/i,
  )
  if (safePoint) {
    const reason = safePointReason(safePoint[1].trim())
    return (
      `Сессия ещё не в безопасной точке: ${reason}. ` +
      "Дождитесь завершения хода или остановите её командой /stop и повторите."
    )
  }

  const rules = [
    [
      /Source machine (\S+) is unreachable[^.]*\./i,
      "Исходная машина {0} недоступна. Включите её, проверьте OpenCode и " +
        "Tailscale, затем повторите перенос.",
    ],
    [
      /Machine (\S+) is unreachable[^.]*\./i,
      "Машина {0} недоступна. Включите её, проверьте OpenCode и помощник " +
        "Herdr, затем повторите.",
    ],
    [
      /Target repository is at (\S+), .*?expects (\S+)/i,
      "Целевой репозиторий на коммите {0}, а нужен {1}. Выполните git fetch " +
        "и checkout {1} на целевой машине, затем повторите.",
    ],
    [
      /Working directory on (\S+) is not a git repository/i,
      "Рабочая директория на {0} не является git-репозиторием. Склонируйте " +
        "проект или укажите корректный путь.",
    ],
    [
      /Herdr helper is not configured on (\S+)/i,
      "Помощник Herdr на {0} не настроен. Запустите и настройте herdr-helper " +
        "на этой машине, затем повторите.",
    ],
    [
      /Model (\S+) is not available on (\S+)/i,
      "Модель {0} недоступна на {1}. Выберите другую машину или " +
        "включите/установите модель на целевой машине.",
    ],
    [
      /Runtime session no longer exists on (\S+)/i,
      "Сессия среды выполнения больше не существует на {0}. Восстановите её " +
        "из истории или создайте новую сессию.",
    ],
    [
      /No snapshot available for this session/i,
      "У сессии нет снимка истории. Сначала архивируйте её, чтобы создать " +
        "переносимый снимок.",
    ],
    [
      /Snapshot contains no messages/i,
      "В снимке нет сообщений для восстановления. Создайте новый снимок " +
        "после появления сообщений.",
    ],
    [
      /Snapshot secret vault entries are missing/i,
      "В хранилище секретов не хватает данных для этого снимка. Восстановите " +
        "хранилище из бэкапа или создайте новый снимок.",
    ],
    [
      /Cannot export runtime transcript/i,
      "Не удалось экспортировать транскрипт среды выполнения. Проверьте " +
        "OpenCode на исходной машине и повторите.",
    ],
    [
      /Cannot verify git state/i,
      "Не удалось проверить состояние git. Проверьте помощник Herdr и " +
        "доступность рабочей директории.",
    ],
    [
      /OpenCode request timed out/i,
      "OpenCode не ответил вовремя. Проверьте машину, VPN/Tailscale и " +
        "повторите.",
    ],
    [
      /OpenCode is unreachable/i,
      "OpenCode недоступен. Проверьте, что сервер OpenCode запущен на машине, " +
        "и повторите.",
    ],
    [
      /OpenCode rejected the runtime credential/i,
      "OpenCode отклонил учётные данные. Переавторизуйте среду выполнения на " +
        "машине и повторите.",
    ],
    [
      /Session has no runtime to (?:reopen|transfer)/i,
      "У сессии нет среды выполнения. Восстановите её из истории или создайте " +
        "новую сессию.",
    ],
    [
      /Session has no working directory/i,
      "У сессии не указана рабочая директория. Задайте её и повторите.",
    ],
    [
      /Target machine is the current owner/i,
      "Целевая машина уже является владельцем сессии. Выберите другую машину.",
    ],
    [
      /Session (\S+) not found/i,
      "Сессия {0} не найдена. Обновите список и повторите.",
    ],
    [
      /Herdr helper (?!POST \/git\/sync).*failed/i,
      "Помощник Herdr вернул ошибку. Проверьте, что сервис запущен, токен " +
        "верный и рабочая директория существует.",
    ],
    [
      /OpenCode error/i,
      "OpenCode вернул ошибку. Проверьте среду выполнения на машине и " +
        "повторите; если ошибка повторится — посмотрите логи.",
    ],
    [
      /Path does not exist/i,
      "Указанный путь не существует. Проверьте рабочую директорию на машине " +
        "и повторите.",
    ],
    [
      /Target working tree has local changes not present in commit (\S+):\s*([\s\S]*?)\.\s*Commit or stash/i,
      "На целевой машине есть локальные изменения, которых нет в коммите " +
        "{0}: {1}. Закоммитьте или уберите их и повторите.",
    ],
    [
      /Commit (\S+) is not available on origin/i,
      "Коммит {0} не отправлен в origin. Сделайте git push на исходной машине " +
        "или проверьте SSH-доступ между машинами и повторите перенос.",
    ],
    [
      /Cannot fetch commit (\S+) from source/i,
      "Не удалось получить коммит {0} с исходной машины по SSH. Проверьте " +
        "SSH-доступ между машинами и повторите.",
    ],
    [
      /Target has (\d+) local commit\(s\) not present in (\S+)/i,
      "На целевой машине есть {0} локальных коммитов, которых нет в {1}. " +
        "Сначала приведите git в порядок (fetch/rebase) и повторите.",
    ],
    [
      /Cannot fetch origin/i,
      "Не удалось обновить git на целевой машине из origin. Проверьте доступ " +
        "к remote и повторите.",
    ],
    [
      /Repository has no origin remote/i,
      "У репозитория на целевой машине нет origin. Добавьте remote или " +
        "выполните checkout нужного коммита вручную.",
    ],
    [
      /Not a git repository:\s*(\S+)/i,
      "Рабочая директория {0} не является git-репозиторием. Склонируйте " +
        "проект или восстановите .git и повторите.",
    ],
  ]

  for (const [pattern, template] of rules) {
    const found = match(text, pattern)
    if (found) {
      return template.replace(/\{(\d+)\}/g, (_, index) => found[Number(index) + 1] || "")
    }
  }

  return (
    "Не удалось выполнить действие.\n\n" +
    `Техническая ошибка: ${text || "неизвестная ошибка"}\n\n` +
    GENERIC_HINT
  )
}
