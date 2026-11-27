# Orchestrator

Central session management service for herdr-opencode.

## Architecture

- **FastAPI** - REST API
- **PostgreSQL** - Persistent storage
- **SQLAlchemy** - ORM
- **Alembic** - Database migrations
- **Structlog** - Structured logging with secret redaction

## Components

- `app/api/routes.py` - REST API endpoints
- `app/services/session_manager.py` - Session lifecycle management
- `app/models/core.py` - Database models
- `app/schemas/core.py` - Pydantic schemas
- `app/db/session.py` - Database connection
- `app/core/config.py` - Configuration
- `app/core/logging.py` - Logging setup

## Setup

### 1. Database

```bash
# Setup PostgreSQL database
../../scripts/setup-db.sh

# This creates:
# - User: herdr
# - Password: herdr_password
# - Database: herdr_orchestrator
# - Connection string for .env
```

### 2. Configuration

```bash
# Copy example config
cp .env.example .env

# Edit .env with your settings
nano .env
```

**Обязательные переменные:**
- `DATABASE_URL` - connection string из setup-db.sh
- `SECRET_KEY` - сгенерируйте: `openssl rand -hex 32`

**Опциональные:**
- `HOST` (default: 0.0.0.0)
- `PORT` (default: 8000)
- `LOG_LEVEL` (default: INFO)

**📚 Полная инструкция:** [../../doc/ENV_SETUP.md](../../doc/ENV_SETUP.md)

### 3. Python Environment

```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install dev dependencies (для тестов)
pip install pytest pytest-asyncio httpx
```

### 4. Database Migrations

```bash
# Apply migrations
alembic upgrade head

# Verify
alembic current
```

### 5. Start Service

**Вариант А: Через скрипт (рекомендуется)**
```bash
../../scripts/start-orchestrator.sh
```

**Вариант Б: Вручную**
```bash
cd src/orchestrator
source venv/bin/activate
python -m app.main
```

Server runs on `http://localhost:8000`

API docs: `http://localhost:8000/docs`

## Production Deployment

### Systemd Service (Recommended)

Для автоматического запуска при загрузке системы используйте systemd service.

**1. Установить service:**
```bash
../../scripts/manage-orchestrator-service.sh install
```

**2. Запустить service:**
```bash
../../scripts/manage-orchestrator-service.sh start
```

**3. Включить autostart:**
```bash
../../scripts/manage-orchestrator-service.sh enable
```

**4. Проверить status:**
```bash
../../scripts/manage-orchestrator-service.sh status
```

**Управление service:**
```bash
# Остановить
./scripts/manage-orchestrator-service.sh stop

# Перезапустить
./scripts/manage-orchestrator-service.sh restart

# Логи (live)
./scripts/manage-orchestrator-service.sh logs

# Отключить autostart
./scripts/manage-orchestrator-service.sh disable

# Удалить service
./scripts/manage-orchestrator-service.sh uninstall
```

**Особенности:**
- User-mode systemd (не требует root, запускается от текущего пользователя)
- Автоматический перезапуск при сбоях
- Интеграция с journald для логов
- Security hardening (NoNewPrivileges, PrivateTmp)
- Lingering режим для запуска без логина пользователя

**Проверить что service работает после перезагрузки:**
```bash
sudo reboot
# После загрузки:
./scripts/manage-orchestrator-service.sh status
curl http://localhost:8000/api/v1/health
```

### 6. Verify Installation

```bash
# Health check
curl http://localhost:8000/api/v1/health

# Expected response:
# {
#   "status": "ok",
#   "database": "connected",
#   "timestamp": "2026-10-22T..."
# }

# API documentation
open http://localhost:8000/docs  # macOS
xdg-open http://localhost:8000/docs  # Linux
```

## API Overview

### Health
- `GET /api/v1/health` - Health check

### Projects
- `POST /api/v1/projects` - Create project
- `GET /api/v1/projects` - List projects
- `GET /api/v1/projects/{id}` - Get project

### Machines
- `POST /api/v1/machines` - Register machine
- `GET /api/v1/machines` - List machines
- `PATCH /api/v1/machines/{id}` - Update machine status

### Sessions
- `POST /api/v1/sessions` - Create session (optionally start runtime)
- `GET /api/v1/sessions` - List sessions (with filters)
- `GET /api/v1/sessions/{id}` - Get session
- `POST /api/v1/sessions/{id}/pause` - Interrupt runtime / pause
- `POST /api/v1/sessions/{id}/resume` - Resume logical state
- `POST /api/v1/sessions/{id}/stop` - Stop and interrupt
- `POST /api/v1/sessions/{id}/complete` - Explicit completion
- `POST /api/v1/sessions/{id}/heartbeat` - Heartbeat
- `POST /api/v1/sessions/{id}/transfer` - Transfer lease/runtime (idempotent)
- `GET /api/v1/sessions/{id}/events` - Get events (cursor-based)
- `POST /api/v1/sessions/{id}/messages` - Send message to runtime
- `GET /api/v1/sessions/{id}/messages` - Local message log
- `GET /api/v1/sessions/{id}/permissions` - Permission log
- `POST /api/v1/sessions/{id}/permissions/{permission_id}` - Approve/deny
- `POST /api/v1/sessions/{id}/sync` - Force runtime sync
- `GET /api/v1/sessions/{id}/forms` - Pending agent questions
- `POST /api/v1/sessions/{id}/forms/{form_id}` - Reply to a question
- `GET /api/v1/sessions/{id}/diff` - Runtime diff
- `GET /api/v1/snapshot` - Active sessions + pending permissions
- `GET /api/v1/permissions/{permission_id}` - Permission by runtime ID

### Runtime control
- `PUT /api/v1/machines/{id}/runtime` - Store OpenCode API URL + credential
- `GET /api/v1/machines/{id}/runtime/status` - Reachability/auth check
- `GET /api/v1/machines/{id}/models` - Models with provider, context/output limits
- `GET /api/v1/machines/{id}/providers` - Runtime providers (no settings/secrets)
- `GET /api/v1/machines/{id}/auth` - Safe credentials metadata only
- `POST /api/v1/machines/{id}/auth/{credential_id}/activate` - Explicit account switch
- `PUT /api/v1/machines/{id}/helper` - Configure Herdr machine helper
- `GET /api/v1/machines/{id}/herdr/panes` - Live Herdr panes
- `POST /api/v1/sessions/{id}/herdr/open` - Open/return session pane
- `POST /api/v1/sessions/{id}/activate` - Reopen/transfer a finished session
- `POST /api/v1/sessions/{id}/archive` - Snapshot and hide a finished session
- `POST /api/v1/sessions/{id}/deferred-transfer` - Archive and queue a restore for a target machine
- `GET /api/v1/sessions/{id}/deferred-restore` - Deferred restore intent state
- `POST /api/v1/sessions/{id}/deferred-restore/cancel` - Cancel a deferred restore
- `POST /api/v1/sessions/{id}/deferred-restore/retry` - Retry a failed deferred restore
- Background `deferred_restore` job every 30 seconds: when the target machine
  becomes reachable, restores the snapshot and bumps the session generation
- Background `runtime_sync` job every 3 seconds
- Transfer clears inherited runtime `outcome` and re-indexes imported history
  without emitting `session.message_added` events
- Secrets are redacted to `[secret:...]` placeholders, stored in an encrypted
  vault and resolved during import; events/logs contain only the count
- Background `pane_sync` job every 3 seconds: follows the OpenCode session shown
  in each Herdr pane and emits `session.pane_switched`; closed panes emit
  `session.pane_closed`
- Auto-deny expired permissions; usage deltas recorded from runtime counters

## Key Features

### Stable Session IDs
Logical session ID is independent of runtime session ID or machine ID.

### Lease Management
- Each session has `owner_machine_id` and monotonic `lease_epoch`
- Heartbeat validates both owner and epoch
- Transfer atomically increments epoch
- Stale lease requests rejected

### Transactional Events
Events recorded in same transaction as state changes via transactional outbox pattern.

### Idempotency
Dangerous operations use `request_id` - repeated requests don't duplicate action.

### Audit Trail
Critical actions logged with redacted secrets.

### Secret Redaction
Passwords, tokens, API keys automatically redacted from logs.

## Database Schema

### projects
Project configuration and policies.

### machines
Registered machines with capabilities (no secrets).

### logical_sessions
Session state with lease management.

### events
Transactional outbox for events, cursor-based pagination.

### audit_records
Audit log for critical actions.

## Development

### Migrations

```bash
cd src/orchestrator

# Create migration
alembic revision -m "description"

# Apply migrations
alembic upgrade head

# Rollback
alembic downgrade -1
```

### Testing

```bash
cd src/orchestrator
source venv/bin/activate

# Install test dependencies
pip install pytest pytest-asyncio httpx

# Run tests
pytest tests/ -v

# Expected: 7 passed, 7 warnings
```

## Troubleshooting

### ❌ Error: No config file 'alembic.ini' found

**Проблема:**
```
FAILED: No config file 'alembic.ini' found, or file has no '[alembic]' section
```

**Причина:** Файлы миграций находятся не в той директории.

**Решение:**
Убедитесь что `alembic.ini` и папка `migrations/` находятся в `src/orchestrator/`:
```bash
ls src/orchestrator/alembic.ini
ls src/orchestrator/migrations/

# Если файлы в корне проекта — переместите:
mv alembic.ini src/orchestrator/
mv migrations src/orchestrator/
```

### ❌ Error: type "sessionstatus" already exists

**Проблема:**
```
psycopg2.errors.DuplicateObject: type "sessionstatus" already exists
```

**Причина:** База данных уже содержит схему (например из тестов).

**Решение 1: Пометить миграцию как применённую**
```bash
cd src/orchestrator
source venv/bin/activate
alembic stamp head
```

**Решение 2: Пересоздать БД (⚠️ удалит все данные)**
```bash
sudo -u postgres psql -c "DROP DATABASE herdr_orchestrator;"
../../scripts/setup-db.sh
cd src/orchestrator && alembic upgrade head
```

### ❌ Error: .env file not found

**Проблема:**
```
Error: .env file not found
Copy .env.example to .env and configure it first
```

**Решение:**
```bash
cd src/orchestrator
cp .env.example .env
nano .env  # заполните DATABASE_URL и SECRET_KEY
```

### ❌ Database connection failed

**Проблема:**
```
sqlalchemy.exc.OperationalError: could not connect to server
```

**Возможные причины и решения:**

1. **PostgreSQL не запущен:**
   ```bash
   sudo systemctl status postgresql  # Linux
   brew services list  # macOS
   
   # Запустить если не запущен:
   sudo systemctl start postgresql  # Linux
   brew services start postgresql  # macOS
   ```

2. **База данных не создана:**
   ```bash
   ../../scripts/setup-db.sh
   ```

3. **Неверный DATABASE_URL в .env:**
   - Проверьте формат: `postgresql://USER:PASSWORD@HOST:PORT/DATABASE`
   - Проверьте что password в URL encoded если содержит спецсимволы

4. **Права доступа:**
   ```bash
   sudo -u postgres psql
   GRANT ALL PRIVILEGES ON DATABASE herdr_orchestrator TO herdr;
   ```

### ❌ SECRET_KEY too short

**Проблема:**
```
ValueError: SECRET_KEY must be at least 32 characters
```

**Решение:**
```bash
# Сгенерировать новый ключ
openssl rand -hex 32

# Вставить в .env
SECRET_KEY=<сгенерированный_ключ>
```

### ❌ Port already in use

**Проблема:**
```
OSError: [Errno 98] Address already in use
```

**Решение:**

1. **Найти процесс использующий порт:**
   ```bash
   lsof -i :8000
   # или
   sudo netstat -tulpn | grep :8000
   ```

2. **Убить процесс:**
   ```bash
   kill <PID>
   ```

3. **Или изменить порт в .env:**
   ```bash
   PORT=8001
   ```

### ❌ Alembic: Can't locate revision

**Проблема:**
```
alembic.util.exc.CommandError: Can't locate revision identified by 'xyz'
```

**Решение:**
```bash
# Сбросить до начала
alembic downgrade base

# Применить заново
alembic upgrade head
```

### ❌ Module not found errors

**Проблема:**
```
ModuleNotFoundError: No module named 'fastapi'
```

**Решение:**
```bash
# Убедитесь что venv активирован
source venv/bin/activate

# Переустановите зависимости
pip install -r requirements.txt
```

### ⚠️ Health check returns 503

**Проблема:**
Health endpoint отвечает но status="error"

**Решение:**
```bash
# Проверьте логи
tail -f logs/orchestrator.log

# Обычно это проблема с БД - проверьте connection
psql $DATABASE_URL
```

### 📝 Логи для диагностики

```bash
# Логи сервера (если запущен через скрипт)
tail -f logs/orchestrator.log

# Или запустите вручную чтобы видеть логи в терминале
cd src/orchestrator
source venv/bin/activate
python -m app.main
```

## Integration with Phase 4

Phase 4 bash scripts (`scripts/session_transfer.sh`) will call this API:

1. **Create session** via API
2. **Transfer protocol** phases use:
   - `POST /sessions/{id}/transfer` to initiate
   - Lease validation via heartbeat
   - Event stream for coordination
3. **Lease transferred** atomically with epoch increment

## Security

- Secrets never in database (only references)
- Structured logging redacts sensitive fields
- Request IDs prevent replay attacks
- Lease epoch prevents concurrent access
- Audit trail for accountability

## Status

Phases 5–10 implementation: ✅ Complete

- REST API, events, lease protocol
- Providers/accounts/credentials, usage/budgets
- Policy engine + model router
- OpenCode v2 HTTP runtime control
- Runtime sync, permissions, forms, diff, export/import
- Explicit completion, reconnect snapshot, transfer idempotency and secret scan

**Tests:** 33 passed (`./venv/bin/python -m pytest tests -q`).

**Deployment (current):** systemd user service on the work desktop,
`HOST=192.0.2.10`, database `postgresql:///herdr_orchestrator`.
See `docs/PRODUCTION_DEPLOYMENT.md` and `docs/work/phase_10/STATUS.md`.
