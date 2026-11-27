import { test } from "node:test"
import assert from "node:assert/strict"

import { HerdrApiError } from "../client.js"
import { createRuntime, runHerdrCommand } from "../commands.js"

function makeDialog(answers = {}) {
  const calls = { alerts: [], confirms: [], selects: [] }
  const dialog = {
    async alert(options) {
      calls.alerts.push(options)
    },
    async confirm(options) {
      calls.confirms.push(options)
      const answer = answers.confirm?.shift?.()
      return typeof answer === "function" ? answer() : (answer ?? true)
    },
    async select(options) {
      calls.selects.push(options)
      const answer = answers.select?.shift?.()
      return typeof answer === "function" ? answer() : answer
    },
  }
  return { dialog, calls }
}

function makeRuntime({ route, client, dialog }) {
  return {
    context: {
      ui: { router: { current: () => route } },
    },
    client,
    dialog,
    toast: { show() {} },
    options: { autoRestore: true },
  }
}

const SESSION = {
  id: "sess-import-8b38a0ab36d5",
  project_id: "proj-1",
  runtime_session_id: "ses_abc",
  status: "running",
  owner_machine_id: "laptop",
  generation: 3,
  herdr_pane_id: "w1:p1",
  working_dir: "/tmp/proj",
}

test("status shows the session and deferred state", async () => {
  const { dialog, calls } = makeDialog()
  const runtime = makeRuntime({
    route: { type: "session", sessionID: "ses_abc" },
    client: {
      async sessionByRuntime() {
        return SESSION
      },
      async listProjects() {
        return [{ id: "proj-1", name: "solovok.ru" }]
      },
      async deferredRestore() {
        return { state: "pending", attempts: 2, auto_restore: true }
      },
    },
    dialog,
  })

  await runHerdrCommand(runtime, "status")

  assert.equal(calls.alerts.length, 1)
  const message = calls.alerts[0].message
  assert.match(message, /solovok\.ru/)
  assert.match(message, /Generation: 3/)
  assert.match(message, /pending/)
})

test("transfer to an offline target offers archive/defer/cancel", async () => {
  const { dialog, calls } = makeDialog({
    confirm: [() => true],
    select: [() => "desktop", () => "defer"],
  })
  let deferred = null
  const runtime = makeRuntime({
    route: { type: "session", sessionID: "ses_abc" },
    client: {
      async sessionByRuntime() {
        return SESSION
      },
      async listMachines() {
        return [
          { id: "laptop", name: "Laptop", runtime_configured: true },
          { id: "desktop", name: "Desktop", runtime_configured: true },
        ]
      },
      async transfer() {
        throw new HerdrApiError("offline", 409, {
          code: "target_unreachable",
          target_machine_id: "desktop",
        })
      },
      async deferTransfer(sessionId, target) {
        deferred = { sessionId, target }
        return { deferred_restore: { auto_restore: true } }
      },
    },
    dialog,
  })

  await runHerdrCommand(runtime, "transfer")

  assert.deepEqual(deferred, {
    sessionId: SESSION.id,
    target: "desktop",
  })
  const offlineOptions = calls.selects[1].options.map((option) => option.value)
  assert.deepEqual(offlineOptions, ["archive", "defer", "cancel"])
})

test("archive requires two confirmations", async () => {
  const { dialog, calls } = makeDialog({ confirm: [() => true, () => false] })
  let archived = false
  const runtime = makeRuntime({
    route: { type: "session", sessionID: "ses_abc" },
    client: {
      async sessionByRuntime() {
        return SESSION
      },
      async archive() {
        archived = true
      },
    },
    dialog,
  })

  await runHerdrCommand(runtime, "archive")

  assert.equal(calls.confirms.length, 2)
  assert.equal(archived, false)
})

test("history restores the selected archived session", async () => {
  const { dialog } = makeDialog({
    confirm: [() => true],
    select: [() => "sess-old", () => "desktop"],
  })
  let activated = null
  const runtime = makeRuntime({
    route: { type: "session", sessionID: "ses_abc" },
    client: {
      async listSessions() {
        return [
          {
            id: "sess-old",
            project_id: "proj-1",
            owner_machine_id: "laptop",
            archived_at: "2026-10-31T00:00:00Z",
            generation: 1,
          },
        ]
      },
      async listProjects() {
        return [{ id: "proj-1", name: "solovok.ru" }]
      },
      async listMachines() {
        return [{ id: "desktop", name: "Desktop", runtime_configured: true }]
      },
      async activate(sessionId, target) {
        activated = { sessionId, target }
        return { id: sessionId }
      },
    },
    dialog,
  })

  await runHerdrCommand(runtime, "history")

  assert.deepEqual(activated, { sessionId: "sess-old", target: "desktop" })
})

test("runtime dialog wraps long alert messages", async () => {
  let captured
  const base = {
    async alert(options) {
      captured = options
    },
    async confirm() {
      return true
    },
    async select() {
      return undefined
    },
    show() {},
    async prompt() {
      return undefined
    },
    set() {},
    clear() {},
  }
  const runtime = createRuntime({
    ui: { dialog: base, toast: { show() {} }, router: { current: () => ({}) } },
    options: {},
  })
  const long =
    "В исходной рабочей копии есть незакоммиченные изменения, " +
    "которые нужно закоммитить или убрать перед переносом сессии."
  await runtime.dialog.alert({ title: "Herdr: ошибка", message: long })
  assert.ok(captured.message.includes("\n"))
  assert.ok(captured.message.split("\n").every((line) => line.length <= 72))
})

test("status error is translated and wrapped", async () => {
  let captured
  const base = {
    async alert(options) {
      captured = options
    },
    async confirm() {
      return true
    },
    async select() {
      return undefined
    },
    show() {},
    async prompt() {
      return undefined
    },
    set() {},
    clear() {},
  }
  const runtime = createRuntime({
    ui: {
      dialog: base,
      toast: { show() {} },
      router: { current: () => ({ type: "session", sessionID: "ses_abc" }) },
    },
    options: {},
  })
  runtime.client.sessionByRuntime = async () => {
    throw new HerdrApiError(
      "Source working tree is dirty; commit or stash changes first: src/a.py",
      409,
    )
  }

  await runHerdrCommand(runtime, "status")

  assert.match(captured.message, /исходной рабочей копии/)
  assert.match(captured.message, /Закоммитьте/)
  assert.ok(captured.message.includes("\n"))
})

test("pending can cancel a deferred restore", async () => {
  const { dialog } = makeDialog({ select: [() => "cancel"] })
  let cancelled = false
  const runtime = makeRuntime({
    route: { type: "session", sessionID: "ses_abc" },
    client: {
      async sessionByRuntime() {
        return SESSION
      },
      async deferredRestore() {
        return { state: "failed", attempts: 3, auto_restore: true }
      },
      async cancelDeferredRestore() {
        cancelled = true
      },
    },
    dialog,
  })

  await runHerdrCommand(runtime, "pending")

  assert.equal(cancelled, true)
})
