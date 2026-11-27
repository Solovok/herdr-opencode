# Phase 10: Telegram Gateway — Implementation

**Status:** ✅ Complete (2026-10-26)

Актуальное описание реализации, команд и архитектуры — в
[`src/gateway/README.md`](../../../src/gateway/README.md) и
[`STATUS.md`](./STATUS.md).

Коротко:

- Gateway (FastAPI + python-telegram-bot) вызывает только REST API
  оркестратора.
- Оркестратор управляет OpenCode v2 HTTP API по Tailscale (basic auth).
- Команды управления: `/new`, `/show`, `/send`, `/pause`, `/stop`, `/sync`,
  `/transfer`, `/approve`, `/deny`, `/answer`, `/newbudget`.
- Уведомления: permissions, forms, budget/quota, failures, transfers.
- Состояние: SQLite (FSM, подписки, throttle, cursor, dedup, audit).
- Первый запуск не проигрывает историю событий в Telegram.

Документ оставлен как историческая ссылка; источник истины — README и код.
