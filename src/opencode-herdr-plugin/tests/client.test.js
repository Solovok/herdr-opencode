import { test } from "node:test"
import assert from "node:assert/strict"
import http from "node:http"

import { HerdrApiError, HerdrClient, newRequestId } from "../client.js"

async function withServer(handler, run) {
  const server = http.createServer(handler)
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve))
  const { port } = server.address()
  try {
    await run(`http://127.0.0.1:${port}/api/v1`)
  } finally {
    await new Promise((resolve) => server.close(resolve))
  }
}

function json(response, status, body) {
  response.writeHead(status, { "content-type": "application/json" })
  response.end(JSON.stringify(body))
}

test("looks up a session by runtime id", async () => {
  await withServer(
    (request, response) => {
      assert.equal(request.method, "GET")
      assert.equal(request.url, "/api/v1/sessions/by-runtime/ses_abc")
      json(response, 200, { id: "sess-1", runtime_session_id: "ses_abc" })
    },
    async (base) => {
      const client = new HerdrClient(base)
      const session = await client.sessionByRuntime("ses_abc")
      assert.equal(session.id, "sess-1")
    },
  )
})

test("looks up a session by pane id and escapes the value", async () => {
  await withServer(
    (request, response) => {
      assert.equal(request.url, "/api/v1/sessions/by-pane/w1K%3Ap1")
      json(response, 200, { id: "sess-1", herdr_pane_id: "w1K:p1" })
    },
    async (base) => {
      const client = new HerdrClient(base)
      const session = await client.sessionByPane("w1K:p1")
      assert.equal(session.id, "sess-1")
    },
  )
})

test("preserves a structured target_unreachable error", async () => {
  await withServer(
    (request, response) => {
      json(response, 409, {
        detail: {
          code: "target_unreachable",
          message: "Herdr helper on desktop is unreachable",
          target_machine_id: "desktop",
        },
      })
    },
    async (base) => {
      const client = new HerdrClient(base)
      await assert.rejects(
        client.transfer("sess-1", "desktop", "req-1"),
        (error) => {
          assert.ok(error instanceof HerdrApiError)
          assert.equal(error.status, 409)
          assert.equal(error.details.code, "target_unreachable")
          assert.equal(error.details.target_machine_id, "desktop")
          assert.match(error.message, /unreachable/)
          return true
        },
      )
    },
  )
})

test("sends deferred transfer options", async () => {
  await withServer(
    async (request, response) => {
      assert.equal(request.method, "POST")
      assert.equal(request.url, "/api/v1/sessions/sess-1/deferred-transfer")
      let body = ""
      for await (const chunk of request) body += chunk
      const payload = JSON.parse(body)
      assert.equal(payload.target_machine_id, "desktop")
      assert.equal(payload.auto_restore, false)
      assert.equal(payload.working_dir, "/tmp/proj")
      json(response, 200, {
        session: { id: "sess-1" },
        deferred_restore: { id: "intent-1", auto_restore: false },
      })
    },
    async (base) => {
      const client = new HerdrClient(base)
      const result = await client.deferTransfer("sess-1", "desktop", "req-1", {
        autoRestore: false,
        workingDir: "/tmp/proj",
      })
      assert.equal(result.deferred_restore.auto_restore, false)
    },
  )
})

test("lists archived sessions when asked", async () => {
  await withServer(
    (request, response) => {
      assert.equal(
        request.url,
        "/api/v1/sessions?include_archived=true&limit=1000",
      )
      json(response, 200, [{ id: "sess-old", archived_at: "2026-10-31T00:00:00Z" }])
    },
    async (base) => {
      const client = new HerdrClient(base)
      const sessions = await client.listSessions(true)
      assert.equal(sessions[0].id, "sess-old")
    },
  )
})

test("newRequestId returns a unique non-empty string", () => {
  const first = newRequestId()
  const second = newRequestId()
  assert.ok(first)
  assert.notEqual(first, second)
})
