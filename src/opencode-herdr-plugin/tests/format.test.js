import { test } from "node:test"
import assert from "node:assert/strict"

import {
  deferredLabel,
  machineName,
  projectName,
  sessionTitle,
  shortId,
  statusLabel,
} from "../format.js"

test("translates session statuses", () => {
  assert.equal(statusLabel("running"), "работает")
  assert.equal(statusLabel("waiting_permission"), "ждёт разрешения")
  assert.equal(statusLabel(undefined), "—")
  assert.equal(statusLabel("custom"), "custom")
})

test("shortens ids to the tail", () => {
  assert.equal(shortId("sess-import-8b38a0ab36d5"), "ab36d5")
  assert.equal(shortId(null), "—")
})

test("resolves project and machine names", () => {
  const projects = [{ id: "proj-1", name: "solovok.ru" }]
  assert.equal(projectName(projects, "proj-1"), "solovok.ru")
  assert.equal(projectName(projects, "missing"), "missing")
  assert.equal(machineName({ id: "desktop", name: "Desktop" }), "Desktop")
  assert.equal(machineName(undefined), "—")
})

test("builds a compact session title", () => {
  const projects = [{ id: "proj-1", name: "solovok.ru" }]
  const session = { id: "sess-import-8b38a0ab36d5", project_id: "proj-1" }
  assert.equal(sessionTitle(projects, session), "solovok.ru · ab36d5")
})

test("describes deferred intent state", () => {
  assert.equal(deferredLabel(null), "нет")
  assert.match(
    deferredLabel({ state: "pending", attempts: 2, auto_restore: true }),
    /pending · авто, попыток: 2/,
  )
  assert.match(
    deferredLabel({ state: "failed", attempts: 1, auto_restore: false }),
    /failed · вручную/,
  )
})
