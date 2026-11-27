/** Slash-command handlers for the Herdr OpenCode TUI plugin. */

import { HerdrApiError, HerdrClient, newRequestId } from "./client.js"
import { formatHerdrError, wrapMessage } from "./errors.js"
import {
  deferredLabel,
  formatDate,
  machineName,
  projectName,
  sessionTitle,
  shortId,
  statusLabel,
} from "./format.js"

export function createRuntime(context) {
  const baseDialog = context.ui.dialog
  const dialog = {
    alert: (options) =>
      baseDialog.alert({ ...options, message: wrapMessage(options.message) }),
    confirm: (options) =>
      baseDialog.confirm({ ...options, message: wrapMessage(options.message) }),
    select: (options) => baseDialog.select(options),
    show: (render, onClose) => baseDialog.show(render, onClose),
    prompt: (options) => baseDialog.prompt(options),
    set: (options) => baseDialog.set(options),
    clear: () => baseDialog.clear(),
  }
  return {
    context,
    dialog,
    toast: context.ui.toast,
    client: new HerdrClient(context.options?.orchestratorUrl, {
      timeoutMs: context.options?.timeoutMs,
    }),
    options: {
      autoRestore: context.options?.autoRestore !== false,
      timeoutMs: context.options?.timeoutMs,
    },
  }
}

export async function runHerdrCommand(runtime, input) {
  try {
    await dispatch(runtime, input)
  } catch (error) {
    await showError(runtime, error)
  }
}

async function dispatch(runtime, input) {
  const parts = tokenize(input)
  const subcommand = parts[0] || ""
  const rest = parts.slice(1)
  switch (subcommand) {
    case "":
    case "menu":
      return menuFlow(runtime)
    case "status":
      return statusFlow(runtime)
    case "transfer":
    case "move":
      return transferFlow(runtime, rest[0])
    case "defer":
    case "later":
      return deferFlow(runtime, rest[0])
    case "history":
      return historyFlow(runtime)
    case "pending":
    case "deferred":
      return pendingFlow(runtime)
    case "archive":
      return archiveFlow(runtime)
    case "help":
    case "?":
      return helpFlow(runtime)
    default:
      await runtime.dialog.alert({
        title: "Herdr",
        message: `Неизвестная команда: ${subcommand}\n\n${HELP_TEXT}`,
      })
  }
}

function tokenize(input) {
  let text = String(input ?? "").trim()
  if (text === "undefined" || text === "null") text = ""
  text = text.replace(/^\/herdr\b/i, "").trim()
  return text.split(/\s+/).filter(Boolean)
}

async function menuFlow(runtime) {
  const action = await runtime.dialog.select({
    title: "Herdr: что сделать?",
    options: [
      {
        title: "Статус сессии",
        value: "status",
        description: "Привязка к машине, generation, pane, отложенный перенос",
      },
      {
        title: "Перенести на машину…",
        value: "transfer",
        description: "Живой перенос; при offline предложит архивировать или отложить",
      },
      {
        title: "Перенести, когда включится…",
        value: "defer",
        description: "Snapshot сейчас, восстановление при появлении машины",
      },
      {
        title: "История сессий",
        value: "history",
        description: "Восстановить архивную сессию из snapshot",
      },
      {
        title: "Отложенное восстановление",
        value: "pending",
        description: "Повторить или отменить ожидающий перенос",
      },
      {
        title: "Архивировать сессию…",
        value: "archive",
        description: "Снять snapshot и закрыть pane (двойное подтверждение)",
      },
      { title: "Справка", value: "help" },
    ],
  })

  switch (action) {
    case "status":
      return statusFlow(runtime)
    case "transfer":
      return transferFlow(runtime)
    case "defer":
      return deferFlow(runtime)
    case "history":
      return historyFlow(runtime)
    case "pending":
      return pendingFlow(runtime)
    case "archive":
      return archiveFlow(runtime)
    case "help":
      return helpFlow(runtime)
  }
}

async function resolveCurrent(runtime) {
  const route = runtime.context.ui.router.current()
  if (!route || route.type !== "session" || !route.sessionID) {
    await runtime.dialog.alert({
      title: "Herdr",
      message: "Откройте сессию OpenCode и повторите команду.",
    })
    return null
  }

  try {
    return await runtime.client.sessionByRuntime(route.sessionID)
  } catch (error) {
    if (error instanceof HerdrApiError && error.status === 404) {
      await runtime.dialog.alert({
        title: "Herdr",
        message:
          "Сессия ещё не найдена в Herdr.\n\n" +
          "Отправьте сообщение в pane и повторите — pane_sync импортирует её " +
          "в течение нескольких секунд.",
      })
      return null
    }
    throw error
  }
}

async function statusFlow(runtime) {
  const session = await resolveCurrent(runtime)
  if (!session) return

  const [projects, intent] = await Promise.all([
    runtime.client.listProjects().catch(() => []),
    runtime.client.deferredRestore(session.id).catch((error) => {
      if (error instanceof HerdrApiError && error.status === 404) return null
      throw error
    }),
  ])

  const lines = [
    `Проект: ${projectName(projects, session.project_id)}`,
    `Логическая сессия: ${session.id}`,
    `OpenCode: ${session.runtime_session_id || "—"}`,
    `Статус: ${statusLabel(session.status)}`,
    `Машина: ${session.owner_machine_id || "—"}`,
    `Generation: ${session.generation ?? 1}`,
    `Pane: ${session.herdr_pane_id || "—"}`,
    `Рабочая папка: ${session.working_dir || "—"}`,
    `Отложенный перенос: ${deferredLabel(intent)}`,
  ]
  if (intent?.last_error) lines.push(`Последняя ошибка: ${intent.last_error}`)

  await runtime.dialog.alert({ title: "Herdr: статус", message: lines.join("\n") })
}

async function transferFlow(runtime, requestedTarget) {
  const session = await resolveCurrent(runtime)
  if (!session) return

  const target = requestedTarget || (await chooseMachine(runtime, session))
  if (!target) return

  const confirmed = await runtime.dialog.confirm({
    title: "Перенести сессию?",
    message:
      `Сессия ${shortId(session.id)} переедет на ${target}.\n\n` +
      "Текущая pane закроется. История и snapshot сохранятся.",
    label: { confirm: "Перенести", cancel: "Отмена" },
  })
  if (!confirmed) return

  runtime.toast.show({ message: `Переношу на ${target}…`, variant: "info" })
  try {
    await runtime.client.transfer(session.id, target, newRequestId())
    runtime.toast.show({
      title: "Herdr",
      message: `Сессия перенесена на ${target}.`,
      variant: "success",
    })
  } catch (error) {
    if (isTargetUnreachable(error)) {
      await offlineFlow(runtime, session, target)
      return
    }
    throw error
  }
}

async function offlineFlow(runtime, session, target) {
  const choice = await runtime.dialog.select({
    title: `⚠️ ${target} недоступен`,
    options: [
      {
        title: "📦 Архивировать",
        value: "archive",
        description: "Снять snapshot и убрать сессию из активных",
      },
      {
        title: "⏳ Перенести, когда включится",
        value: "defer",
        description: "Сохранить в историю и восстановить автоматически",
      },
      { title: "❌ Отмена", value: "cancel" },
    ],
  })

  if (choice === "archive") return archiveFlow(runtime, session)
  if (choice === "defer") return deferFlow(runtime, target, session)
  if (choice === "cancel") {
    runtime.toast.show({ message: "Отменено. Сессия осталась на месте." })
  }
}

async function deferFlow(runtime, requestedTarget, knownSession) {
  const session = knownSession || (await resolveCurrent(runtime))
  if (!session) return

  const target = requestedTarget || (await chooseMachine(runtime, session))
  if (!target) return

  const confirmed = await runtime.dialog.confirm({
    title: "Отложить перенос?",
    message:
      `Сохранить сессию ${shortId(session.id)} в историю и восстановить ` +
      `на ${target}, когда он включится?`,
    label: { confirm: "Сохранить", cancel: "Отмена" },
  })
  if (!confirmed) return

  runtime.toast.show({ message: "Снимаю snapshot…", variant: "info" })
  const result = await runtime.client.deferTransfer(
    session.id,
    target,
    newRequestId(),
    {
      autoRestore: runtime.options.autoRestore,
      workingDir: session.working_dir,
    },
  )
  const intent = result?.deferred_restore
  const auto = intent?.auto_restore === false ? "вручную" : "автоматически"
  runtime.toast.show({
    title: "Herdr",
    message: `Сессия в истории. Восстановлю ${auto}, когда ${target} включится.`,
    variant: "success",
  })
}

async function historyFlow(runtime) {
  const [sessions, projects] = await Promise.all([
    runtime.client.listSessions(true),
    runtime.client.listProjects().catch(() => []),
  ])
  const archived = (sessions || []).filter((session) => session.archived_at)
  if (!archived.length) {
    await runtime.dialog.alert({
      title: "История сессий",
      message: "История пуста.",
    })
    return
  }

  const sessionId = await runtime.dialog.select({
    title: `История сессий (${archived.length})`,
    placeholder: "Поиск по проекту или id…",
    options: archived.map((session) => ({
      title: sessionTitle(projects, session),
      value: session.id,
      description: [
        machineName({ id: session.owner_machine_id }),
        formatDate(session.archived_at),
        `generation ${session.generation ?? 1}`,
      ].join(" · "),
    })),
  })
  if (!sessionId) return

  const target = await chooseMachine(runtime, null, {
    excludeOwner: false,
    title: "Куда восстановить?",
  })
  if (!target) return

  const confirmed = await runtime.dialog.confirm({
    title: "Восстановить сессию?",
    message:
      `Сессия ${shortId(sessionId)} будет импортирована на ${target} ` +
      "из последнего snapshot.",
    label: { confirm: "Восстановить", cancel: "Отмена" },
  })
  if (!confirmed) return

  runtime.toast.show({ message: `Восстанавливаю на ${target}…`, variant: "info" })
  try {
    await runtime.client.activate(sessionId, target, newRequestId())
    runtime.toast.show({
      title: "Herdr",
      message: `Восстановление запущено на ${target}.`,
      variant: "success",
    })
  } catch (error) {
    if (isTargetUnreachable(error)) {
      await runtime.dialog.alert({
        title: "Машина недоступна",
        message:
          `${target} сейчас недоступен. Выберите другую машину или ` +
          "повторите восстановление позже из истории.",
      })
      return
    }
    throw error
  }
}

async function pendingFlow(runtime) {
  const session = await resolveCurrent(runtime)
  if (!session) return

  let intent
  try {
    intent = await runtime.client.deferredRestore(session.id)
  } catch (error) {
    if (error instanceof HerdrApiError && error.status === 404) {
      await runtime.dialog.alert({
        title: "Отложенное восстановление",
        message: "У этой сессии нет отложенного переноса.",
      })
      return
    }
    throw error
  }

  const details = [
    `Состояние: ${intent.state}`,
    `Цель: ${intent.target_machine_id}`,
    `Попыток: ${intent.attempts ?? 0}`,
    `Авто: ${intent.auto_restore ? "да" : "нет"}`,
  ]
  if (intent.last_error) details.push(`Ошибка: ${intent.last_error}`)

  await runtime.dialog.alert({
    title: "Отложенное восстановление",
    message: details.join("\n"),
  })

  const action = await runtime.dialog.select({
    title: "Что сделать?",
    options: [
      {
        title: "Повторить сейчас",
        value: "retry",
        description: "Поставить повторную попытку в очередь",
      },
      {
        title: "Отменить",
        value: "cancel",
        description: "Сессия останется в истории",
      },
      { title: "Закрыть", value: "close" },
    ],
  })

  if (action === "retry") {
    await runtime.client.retryDeferredRestore(session.id)
    runtime.toast.show({
      title: "Herdr",
      message: "Повторная попытка поставлена в очередь.",
      variant: "success",
    })
  } else if (action === "cancel") {
    await runtime.client.cancelDeferredRestore(session.id)
    runtime.toast.show({
      title: "Herdr",
      message: "Отложенное восстановление отменено.",
      variant: "warning",
    })
  }
}

async function archiveFlow(runtime, knownSession) {
  const session = knownSession || (await resolveCurrent(runtime))
  if (!session) return

  const first = await runtime.dialog.confirm({
    title: "Архивировать сессию?",
    message:
      "Будет снят snapshot, сессия уйдёт из активных, текущая pane закроется.",
    label: { confirm: "Продолжить", cancel: "Отмена" },
  })
  if (!first) return

  const second = await runtime.dialog.confirm({
    title: "Точно архивировать?",
    message:
      "Это закроет текущий TUI. Данные и история сохранятся, сессию можно " +
      "будет восстановить из истории.",
    label: { confirm: "Да, архивировать", cancel: "Нет" },
  })
  if (!second) return

  runtime.toast.show({ message: "Архивирую сессию…", variant: "info" })
  await runtime.client.archive(session.id)
  runtime.toast.show({
    title: "Herdr",
    message: "Сессия отправлена в историю.",
    variant: "success",
  })
}

async function helpFlow(runtime) {
  await runtime.dialog.alert({ title: "Herdr", message: HELP_TEXT })
}

async function chooseMachine(runtime, session, options = {}) {
  const excludeOwner = options.excludeOwner !== false
  const machines = await runtime.client.listMachines()
  const candidates = (machines || []).filter((machine) => {
    if (machine.runtime_configured === false) return false
    if (excludeOwner && session && machine.id === session.owner_machine_id) {
      return false
    }
    return true
  })

  if (!candidates.length) {
    await runtime.dialog.alert({
      title: "Herdr",
      message: "Нет другой машины с настроенным runtime.",
    })
    return null
  }

  return runtime.dialog.select({
    title: options.title || "Куда перенести?",
    options: candidates.map((machine) => ({
      title: machine.name || machine.id,
      value: machine.id,
      description: [
        machine.id,
        machine.online_status ? "online" : "offline",
      ].join(" · "),
    })),
  })
}

function isTargetUnreachable(error) {
  return (
    error instanceof HerdrApiError &&
    error.status === 409 &&
    error.details?.code === "target_unreachable"
  )
}

async function showError(runtime, error) {
  await runtime.dialog.alert({
    title: "Herdr: ошибка",
    message: formatHerdrError(error),
  })
}

const HELP_TEXT = [
  "/herdr — меню действий",
  "/herdr status — статус текущей сессии",
  "/herdr transfer [машина] — перенести сессию",
  "/herdr defer [машина] — перенести, когда машина включится",
  "/herdr history — восстановить сессию из истории",
  "/herdr pending — повторить или отменить отложенный перенос",
  "/herdr archive — архивировать текущую сессию",
  "/herdr help — эта справка",
].join("\n")
