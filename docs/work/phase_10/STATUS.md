# Phase 10 Status: Telegram Gateway

**Updated:** 2026-10-26  
**Status:** ✅ Complete (deployed)

## What changed in the final pass

The first pass implemented monitoring only. This pass closed the gap between
the bot and a live agent:

- The orchestrator now controls OpenCode through its v2 HTTP API
  (basic auth, Tailscale reachable).
- `/send`, `/show`, `/pause`, `/stop`, `/sync`, `/transfer`,
  `/approve`, `/deny`, `/answer` operate on a real runtime session.
- Permission requests and agent forms are delivered with inline actions.
- Session and budget creation wizards persist state in SQLite.
- Event cursor and event IDs are persisted; restarts do not replay the history
  and do not duplicate notifications.
- Budget, quota, failure and transfer events are emitted by the orchestrator.

## Implemented

**Bot core**
- `/start`, `/help`, `/status`, `/machines`, `/sessions`, `/usage`, `/budgets`
- `/show`, `/send`, `/pause`, `/stop`, `/complete`, `/sync`, `/transfer`
- `/approve`, `/deny`, `/answer`
- `/new`, `/newbudget`, `/cancel`
- Settings: notification subscriptions, timezone (language RU only)
- Inline menu, confirmations, pagination, back navigation, throttled notifications

**Runtime control (orchestrator)**
- New machine fields: `runtime_api_url`, `runtime_credential_*`
- OpenCode adapter: create/prompt/list messages/list permissions/list forms/
  permission reply/form reply/interrupt/diff/export/import
- Background runtime sync every 3s; pane/session follow sync every 3s
- Message log and permission request log in PostgreSQL
- Usage deltas recorded from runtime counters

**Events**
- `session.created`, `session.status_changed`, `session.message_added`
- `session.permission_requested`, `session.permission_resolved`
- `session.form_requested`, `session.form_replied`
- `session.budget_soft_threshold_reached`, `session.budget_hard_threshold_reached`
- `session.quota_exhausted`
- `session.lease_transferred`, `session.runtime_transferred`, `session.runtime_started`
- `session.progress`, `session.usage_updated`, `session.question_asked`
- `session.budget_warning`, `session.transfer_started/completed/failed`

**Security**
- Telegram token is stored only in `~/.config/herdr-gateway/telegram-bot.token`
  (mode 600); it was purged from Git history.
- `scripts/check-secrets.sh` plus native pre-commit hook
  (`scripts/install-git-hooks.sh`) guard new commits. GitHub Actions is not used.
- User and chat allowlists, per-user rate limiting, audit log.
- Runtime password stored through the credential manager, never in the DB
  or logs.

**Deployment**
- Orchestrator: systemd user service on the work desktop — done and verified.
- Gateway: systemd user service on `gateway-host` — done and verified.
  - Mode: polling via Xray (webhook temporarily disabled).
  - Ingress: FastPanel/nginx on VDS → `192.0.2.12:8443` over Tailscale.
  - Outbound Bot API calls still go through the local Xray HTTP proxy
    `http://127.0.0.1:3128`; the orchestrator API goes directly over Tailscale.
  - The gateway code/venv lives on `/home/gateway-host/HDD_1000Gb/herdr-gateway`.
- OpenCode bridge: TCP forwarder on the Tailscale interface — done on the
  laptop; OpenCode keeps its own basic-auth password.
- `gateway.example.com` (external VDS) has the prepared Telegram webhook ingress
  (`/telegram-webhook` → `192.0.2.12:8443` over Tailscale), currently
  disabled; polling is active.

## Tests

- Orchestrator: 47 passed.
- Gateway: 115 passed.
- Root contract/integration: 117 passed, 3 skipped.
- Adapter: HTTP contract tests with a mocked transport.
- Manual end-to-end on a real OpenCode server:
  create → prompt → messages → permission approve → budget alert → quota →
  form → export/import transfer (idempotent) → session failed → `/complete`.
- Wizards: session and budget creation driven end-to-end against the live
  orchestrator.
- Test sessions/machines/projects were removed from the production database
  after verification.

## Post-audit completion (2026-10-26)

- Transfer is idempotent and scans the exported transcript for secrets.
- Transfer clears inherited runtime `outcome` and silently re-indexes the
  imported transcript, so old messages are not re-posted to Telegram.
- Secrets in the exported transcript are replaced with `[secret:...]`; values
  live in the encrypted transfer vault and are resolved during import. Events
  and logs only contain the count. Target OpenCode DB still gets resolved
  values because the agent needs them in context.
- Permissions are auto-denied after the local TTL.
- `/complete` sets `COMPLETED` and emits the completion notification.
- Reconnect snapshot is delivered when the cursor is missing or stale.
- `/help` is protected by the whitelist and rate limiter; commands and callback
  navigation are audited.
- Native Git pre-commit hook installed; no GitHub Actions dependency.
- Wizard back navigation, session/budget pagination and timezone selection.
- Permission notifications show working directory/metadata and a Diff button.
- Added progress/usage/question/budget/transfer events.
- ASCII usage chart by day and per-100K cost estimate in the wizard.

Still deferred to Phase 12 (Web UI / Telegram Mini App):
- English localization.
- Rich charts (non-ASCII) and full analytics.

## OpenCode Go support (2026-10-26)

- Provider/model catalog in the gateway, grouped by runtime provider, paginated,
  with context/output limits and list prices.
- Safe Go credential metadata (label/org/email/expiry/active) and explicit
  credential activation; no OAuth tokens cross the API boundary.
- Runtime providers are mirrored into the orchestrator registry (no settings or
  headers), so usage `by_provider` works.
- Budgets support `provider` and `model` scopes (migration 009).
- Go plan remaining quota is not exposed by OpenCode API; use token budgets.
  Expired auth/quota errors are explicit failures, never automatic fallback.
- Details: `docs/OPENCODE_GO.md`.

## Telegram forum topics (2026-10-28)

- Telegram переведён на private forum supergroup `Herdr OpenCode`.
- General — системные сообщения и управление; отдельная тема — logical session.
- General полностью изолирован: команды, callbacks и кнопки уведомлений в теме
  не открывают General-меню.
- Темы создаются автоматически вместе с pane; transfer переносит pane, тема
  остаётся; archive удаляет тему; restore создаёт новую.
- Pane follow: `pane_sync` каждые 3s сопоставляет `OC | <title>` с сессиями
  OpenCode и перепривязывает тему при `ctrl+p → Switch session`; неизвестные
  сессии импортируются, старые подавляются и не уходят в General.
- Закрытый pane отсоединяется от сессии; в тему приходит уведомление
  с кнопками «🖥 Открыть» и «🗑 В архив».
- Если целевая сессия уже открыта в другой теме, текущая тема не переключается
  и не закрывается — приходит ссылка на каноническую тему.
- Импортированы существующие OpenCode panes; shell-panes не импортируются.
- Per-topic plain-text chat, per-topic state, MarkdownV2, form inline-кнопки,
  свободный ответ (`custom: true` / поле без options), `/cancel`.
- Голосовые сообщения темы распознаются faster-whisper. По умолчанию —
  локальный `herdr-stt.service` на gateway-host (`127.0.0.1:9005`); резервный
  backend — общий STT router на VDS (`192.0.2.20:9000`).
- Callback-подтверждение best-effort: approve/deny выполняется даже если
  Telegram уже истёк query id.
- Статус в теме: `✅ Принято!` → `⏳ Работаю ...`; удаляется после ответа,
  формы или запроса прав; для сообщений из pane не создаётся.
- Event cursor: timestamp + event_id; polling 2s, runtime sync 3s, pane sync 3s.
- Telegram webhook подготовлен: `gateway.example.com` → Tailscale → gateway-host;
  secret-token, очередь обновлений и `update_id` dedupe. Временно выключен,
  активен polling.
- Webhook keepalive: nginx `keepalive_timeout 604800s`; после длительного
  простоя Telegram всё равно терял соединение, поэтому webhook отключён.
- Private-режим отключён через `whitelist_chat_ids`.
- План и ограничения: `docs/work/telegram_forum_topics/PLAN.md`.

## Known limitations

- Pause is implemented as `interrupt` (the runtime has no suspend/resume).
- Telegram uses the local Xray proxy on `gateway-host` for polling. The webhook
  path through `gateway.example.com`/Tailscale is prepared but unstable: Telegram
  intermittently cannot reach the VDS and messages stay pending.
- Runtime transfer assumes the target machine has the same working directory
  and a reachable OpenCode server. If Herdr is not open on the target, the
  pane is opened later by `pane_sync`; the session itself is already transferred.
- Event polling is 2s; the orchestrator is the source of truth.
- A single gateway instance is supported (webhook/polling singleton).
- EN localization and rich charts are deferred to Phase 12 (Web UI / Mini App).
- Automatic integration tests against the live API/Telegram are Phase 11.
- The transfer vault protects export/events/logs, but the target OpenCode DB
  necessarily contains resolved secret values for agent context.
- Ручное удаление forum-темы пользователем Bot API не сообщает; архив — только
  через pinned-панель или `/archive`.
