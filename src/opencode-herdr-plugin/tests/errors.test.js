import { test } from "node:test"
import assert from "node:assert/strict"

import { formatHerdrError, wrapMessage } from "../errors.js"

test("translates a dirty source tree with a fix hint", () => {
  const text = formatHerdrError(
    new Error(
      "Source working tree is dirty; commit or stash changes first: src/a.py",
    ),
  )
  assert.match(text, /исходной рабочей копии/)
  assert.match(text, /src\/a\.py/)
  assert.match(text, /Закоммитьте/)
  assert.doesNotMatch(text, /working tree is dirty/i)
})

test("translates a dirty target tree and names the machine", () => {
  const text = formatHerdrError(
    new Error(
      "Target working tree on desktop is dirty; commit or stash changes first",
    ),
  )
  assert.match(text, /на desktop/)
  assert.match(text, /git status/)
})

test("translates safe point reasons", () => {
  const text = formatHerdrError(
    new Error(
      "Session is not at a safe point: agent is still working; 2 pending permission(s)",
    ),
  )
  assert.match(text, /агент ещё работает/)
  assert.match(text, /2 ожидающих разрешений/)
  assert.match(text, /\/stop/)
})

test("uses target_unreachable details", () => {
  const error = new Error("Herdr helper on desktop is unreachable")
  error.details = { code: "target_unreachable", target_machine_id: "desktop" }
  const text = formatHerdrError(error)
  assert.match(text, /desktop недоступна/)
  assert.match(text, /Включите её/)
})

test("unknown errors stay readable and keep the technical text", () => {
  const text = formatHerdrError(new Error("Unexpected backend failure"))
  assert.match(text, /Не удалось выполнить действие/)
  assert.match(text, /Unexpected backend failure/)
  assert.match(text, /Повторите действие/)
})

test("translates git alignment failures", () => {
  const missing = formatHerdrError(
    new Error(
      "Herdr helper POST /git/sync failed (409): Commit abc123 is not available on origin. Push it from the source machine and retry.",
    ),
  )
  assert.match(missing, /не отправлен в origin/)
  assert.match(missing, /git push/)

  const local = formatHerdrError(
    new Error(
      "Target working tree has local changes not present in commit abc123: a.txt. Commit or stash them first.",
    ),
  )
  assert.match(local, /локальные изменения/)
  assert.match(local, /a\.txt/)
})

test("wraps long lines and preserves explicit line breaks", () => {
  const message =
    "Первая строка с достаточно длинным текстом, который не должен уходить " +
    "за край окна OpenCode и обрываться.\n\nВторая строка."
  const wrapped = wrapMessage(message, 40)
  assert.ok(wrapped.split("\n").every((line) => line.length <= 40))
  assert.match(wrapped, /\n\nВторая строка\./)
})

test("leaves short messages untouched", () => {
  assert.equal(wrapMessage("Коротко"), "Коротко")
})
