/** Human-readable Russian labels for the Herdr TUI plugin. */

const STATUS_LABELS = {
  created: "создана",
  starting: "запускается",
  running: "работает",
  ready: "готова",
  waiting_user: "ждёт пользователя",
  waiting_permission: "ждёт разрешения",
  paused: "на паузе",
  completed: "завершена",
  failed: "ошибка",
  cancelled: "отменена",
}

export function statusLabel(status) {
  if (!status) return "—"
  return STATUS_LABELS[status] || String(status)
}

export function shortId(id, length = 6) {
  if (!id) return "—"
  return id.length <= length ? id : id.slice(-length)
}

export function machineName(machine) {
  if (!machine) return "—"
  return machine.name || machine.id
}

export function projectName(projects, projectId) {
  const found = (projects || []).find((project) => project.id === projectId)
  return found?.name || projectId || "—"
}

export function formatDate(value) {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

export function deferredLabel(intent) {
  if (!intent) return "нет"
  const attempts = intent.attempts ? `, попыток: ${intent.attempts}` : ""
  const auto = intent.auto_restore === false ? " · вручную" : " · авто"
  return `${intent.state}${auto}${attempts}`
}

export function sessionTitle(projects, session) {
  const project = projectName(projects, session.project_id)
  return `${project} · ${shortId(session.id)}`
}

export function sessionDescription(session) {
  return [
    statusLabel(session.status),
    session.owner_machine_id || "—",
    `generation ${session.generation ?? 1}`,
  ].join(" · ")
}
