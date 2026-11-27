/**
 * HTTP client for the Herdr orchestrator.
 *
 * The OpenCode TUI plugin runs on the same machine as the user's editor and
 * talks to the orchestrator over Tailscale. No secrets are sent: the
 * orchestrator API is protected by network access, not by tokens.
 */

export const DEFAULT_ORCHESTRATOR_URL = "http://100.110.190.78:8000/api/v1"

export class HerdrApiError extends Error {
  constructor(message, status, details) {
    super(message)
    this.name = "HerdrApiError"
    this.status = status
    this.details = details || {}
  }
}

function normaliseBaseUrl(value) {
  return (value || DEFAULT_ORCHESTRATOR_URL).replace(/\/+$/, "")
}

function errorMessage(detail, fallback) {
  if (typeof detail === "string" && detail.trim()) return detail
  if (detail && typeof detail === "object") {
    if (typeof detail.message === "string" && detail.message.trim()) {
      return detail.message
    }
    if (typeof detail.detail === "string" && detail.detail.trim()) {
      return detail.detail
    }
  }
  return fallback
}

export class HerdrClient {
  constructor(baseUrl, options = {}) {
    this.baseUrl = normaliseBaseUrl(baseUrl)
    this.timeoutMs = options.timeoutMs ?? 15_000
  }

  async request(method, path, body) {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutMs)
    let response
    try {
      response = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers: body === undefined ? undefined : { "content-type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      })
    } catch (error) {
      if (error && error.name === "AbortError") {
        throw new HerdrApiError(
          `Оркестратор не ответил за ${Math.round(this.timeoutMs / 1000)} с.`,
          0,
          { code: "timeout" },
        )
      }
      throw new HerdrApiError(
        `Не удалось связаться с оркестратором: ${error?.message || error}`,
        0,
        { code: "network_error" },
      )
    } finally {
      clearTimeout(timer)
    }

    const text = await response.text()
    let payload = undefined
    if (text) {
      try {
        payload = JSON.parse(text)
      } catch {
        payload = text
      }
    }

    if (!response.ok) {
      const detail = payload && typeof payload === "object" ? payload.detail : payload
      throw new HerdrApiError(
        errorMessage(detail, `Оркестратор вернул HTTP ${response.status}`),
        response.status,
        detail && typeof detail === "object" ? detail : {},
      )
    }
    return payload
  }

  sessionByRuntime(runtimeSessionId) {
    return this.request(
      "GET",
      `/sessions/by-runtime/${encodeURIComponent(runtimeSessionId)}`,
    )
  }

  sessionByPane(paneId) {
    return this.request("GET", `/sessions/by-pane/${encodeURIComponent(paneId)}`)
  }

  session(sessionId) {
    return this.request("GET", `/sessions/${encodeURIComponent(sessionId)}`)
  }

  listSessions(includeArchived = false) {
    const suffix = includeArchived ? "?include_archived=true&limit=1000" : ""
    return this.request("GET", `/sessions${suffix}`)
  }

  listMachines() {
    return this.request("GET", "/machines")
  }

  listProjects() {
    return this.request("GET", "/projects")
  }

  transfer(sessionId, targetMachineId, requestId) {
    return this.request("POST", `/sessions/${encodeURIComponent(sessionId)}/transfer`, {
      request_id: requestId,
      target_machine_id: targetMachineId,
      transfer_runtime: true,
    })
  }

  deferTransfer(sessionId, targetMachineId, requestId, options = {}) {
    const body = {
      request_id: requestId,
      target_machine_id: targetMachineId,
    }
    if (options.workingDir) body.working_dir = options.workingDir
    if (options.autoRestore !== undefined) body.auto_restore = options.autoRestore
    return this.request(
      "POST",
      `/sessions/${encodeURIComponent(sessionId)}/deferred-transfer`,
      body,
    )
  }

  deferredRestore(sessionId) {
    return this.request(
      "GET",
      `/sessions/${encodeURIComponent(sessionId)}/deferred-restore`,
    )
  }

  cancelDeferredRestore(sessionId) {
    return this.request(
      "POST",
      `/sessions/${encodeURIComponent(sessionId)}/deferred-restore/cancel`,
    )
  }

  retryDeferredRestore(sessionId) {
    return this.request(
      "POST",
      `/sessions/${encodeURIComponent(sessionId)}/deferred-restore/retry`,
    )
  }

  activate(sessionId, targetMachineId, requestId) {
    return this.request(
      "POST",
      `/sessions/${encodeURIComponent(sessionId)}/activate`,
      {
        request_id: requestId,
        target_machine_id: targetMachineId,
      },
    )
  }

  archive(sessionId) {
    return this.request("POST", `/sessions/${encodeURIComponent(sessionId)}/archive`)
  }
}

export function newRequestId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  return `req-${Date.now()}-${Math.random().toString(16).slice(2)}`
}
