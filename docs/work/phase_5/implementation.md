# Phase 5: Базовый оркестратор

**Дата:** 2026-10-22  
**Статус:** ✅ Завершена  
**Спецификация:** `docs/src/05_Архитектура_и_модель_данных_оркестратора.md`

## Цель

Реализовать ядро оркестратора с базовыми сущностями для управления логическими сессиями через API вместо разрозненных bash-скриптов.

## Выполненные задачи

### 5.1. Технологический стек ✅

**Выбор:**
- Язык: Python 3.11+
- Web framework: FastAPI
- ORM: SQLAlchemy 2.0
- Миграции: Alembic
- База данных: PostgreSQL
- Логирование: structlog

**Обоснование:**
- FastAPI — современный, async, автоматическая документация OpenAPI
- SQLAlchemy 2.0 — мощный ORM с поддержкой сложных транзакций
- PostgreSQL — надёжная СУБД для production
- Structlog — structured logging с редактированием секретов

**Файлы:**
- `src/orchestrator/requirements.txt`
- `src/orchestrator/pyproject.toml`
- `src/orchestrator/.env.example`

### 5.2. База данных ✅

**Схема:**

**Projects** — конфигурация проекта
- `id` (PK)
- `name`, `repo_url`, `default_branch`
- `working_dir_policy`, `allowed_tools`, `instructions`
- Timestamps

**Machines** — зарегистрированные машины (без секретов)
- `id` (PK)
- `name`, `platform`, `capabilities` (JSON)
- `online_status`, `last_seen_at`
- Timestamps

**LogicalSessions** — логические сессии
- `id` (PK)
- `project_id` (FK), `owner_machine_id` (FK)
- `status` (enum), `lease_epoch` (монотонный счётчик)
- `runtime_type`, `runtime_session_id`
- `backend_id`, `provider_id`, `account_id`, `model_id` (пока строки, в фазе 6 станут FK)
- `last_heartbeat_at`, `completed_at`
- Timestamps

**Events** — transactional outbox
- `event_id` (PK)
- `logical_session_id` (FK), `sequence` (уникальный per session)
- `event_type`, `payload` (JSON)
- `timestamp`
- Индексы: `(logical_session_id, sequence)`

**AuditRecords** — audit log
- `id` (autoincrement PK)
- `logical_session_id` (FK nullable)
- `action_type`, `actor`, `details` (JSON, секреты редактированы)
- `timestamp`

**Миграция:**
- `migrations/versions/001_initial_schema.py`
- Создаёт все таблицы, индексы, constraints
- Enum `SessionStatus` для состояний сессии

**Файлы:**
- `app/models/core.py` — SQLAlchemy модели
- `app/db/session.py` — Database session и connection pool
- `migrations/env.py` — Alembic configuration
- `migrations/versions/001_initial_schema.py`
- `alembic.ini`

### 5.3. Pydantic Schemas ✅

**Request/Response модели:**
- `ProjectCreate`, `ProjectResponse`
- `MachineCreate`, `MachineUpdate`, `MachineResponse`
- `SessionCreate`, `SessionResponse`
- `SessionPauseRequest`, `SessionResumeRequest`, `SessionTransferRequest`
- `EventResponse`, `EventListResponse`
- `AuditRecordResponse`
- `HealthResponse`

**Особенности:**
- Валидация входных данных через Pydantic
- Automatic JSON serialization
- OpenAPI documentation generation

**Файлы:**
- `app/schemas/core.py`

### 5.4. Session Manager ✅

**Функции:**
- `create_session()` — создание логической сессии с событием и аудитом
- `get_session()`, `list_sessions()` — получение сессий
- `pause_session()` — пауза с идемпотентностью через `request_id`
- `resume_session()` — возобновление с возможной сменой владельца
- `update_heartbeat()` — обновление heartbeat с проверкой lease
- `transfer_lease()` — атомарная передача lease с инкрементом `lease_epoch`

**Ключевые принципы:**
- Все изменения состояния + события в одной транзакции
- Проверка `request_id` для идемпотентности
- Проверка `lease_epoch` для защиты от stale requests
- Audit log для критичных действий
- Structured logging

**Файлы:**
- `app/services/session_manager.py`

### 5.5. REST API ✅

**Endpoints:**

**Health:**
- `GET /api/v1/health` — проверка состояния, включая DB connection

**Projects:**
- `POST /api/v1/projects` — создать проект
- `GET /api/v1/projects` — список проектов
- `GET /api/v1/projects/{id}` — получить проект

**Machines:**
- `POST /api/v1/machines` — зарегистрировать машину
- `GET /api/v1/machines` — список машин (фильтр online_only)
- `PATCH /api/v1/machines/{id}` — обновить статус

**Sessions:**
- `POST /api/v1/sessions` — создать сессию
- `GET /api/v1/sessions` — список сессий (фильтры: project_id, status, owner_machine_id)
- `GET /api/v1/sessions/{id}` — получить сессию
- `POST /api/v1/sessions/{id}/pause` — пауза (идемпотентно)
- `POST /api/v1/sessions/{id}/resume` — возобновление (идемпотентно)
- `POST /api/v1/sessions/{id}/heartbeat` — heartbeat с валидацией lease
- `POST /api/v1/sessions/{id}/transfer` — передача lease
- `GET /api/v1/sessions/{id}/events` — получить события (cursor-based pagination)

**Особенности:**
- Automatic OpenAPI docs на `/docs`
- Error handling с понятными HTTP статусами
- Query параметры для фильтрации и пагинации
- CORS middleware (для production требуется настройка)

**Файлы:**
- `app/api/routes.py`
- `app/main.py` — FastAPI application factory

### 5.6. Logging и Configuration ✅

**Structured Logging:**
- JSON или console renderer в зависимости от TTY
- Автоматическое редактирование секретов (password, token, api_key, etc.)
- Контекстные поля для трейсинга
- Уровни: DEBUG, INFO, WARN, ERROR

**Configuration:**
- Pydantic Settings для типобезопасной конфигурации
- `.env` файл support
- Обязательные: `DATABASE_URL`, `SECRET_KEY`
- Опциональные: `HOST`, `PORT`, `LOG_LEVEL`

**Файлы:**
- `app/core/logging.py`
- `app/core/config.py`

### 5.7. Setup Scripts ✅

**Database setup:**
```bash
./scripts/setup-db.sh
```
- Создаёт PostgreSQL user и database
- Выводит connection string
- Проверяет что PostgreSQL запущен

**Start orchestrator:**
```bash
./scripts/start-orchestrator.sh
```
- Создаёт virtualenv если нет
- Устанавливает зависимости
- Запускает миграции
- Стартует сервер

**Файлы:**
- `scripts/setup-db.sh`
- `scripts/start-orchestrator.sh`

### 5.8. Testing ✅

**Integration tests:**
- Health check
- Project CRUD
- Machine registration
- Complete session lifecycle
- Idempotent pause
- Lease transfer with epoch validation
- Event pagination with cursors

**Test infrastructure:**
- SQLite in-memory DB для тестов
- FastAPI TestClient
- Pytest fixtures
- Isolated test database per test

**Запуск:**
```bash
cd src/orchestrator
pip install -e ".[dev]"
pytest tests/
```

**Файлы:**
- `tests/test_api.py`
- `pytest.ini`

### 5.9. Documentation ✅

**README:**
- Architecture overview
- Setup instructions
- API overview
- Key features explanation
- Integration with Phase 4
- Security notes
- Next steps

**Файлы:**
- `src/orchestrator/README.md`
- Этот документ: `docs/work/phase_5/implementation.md`

## Критерии приёмки

Из спецификации `docs/src/05_Архитектура_и_модель_данных_оркестратора.md`:

- ✅ **Сессия имеет стабильный ID** — `logical_session.id` независим от runtime_session_id и machine_id
- ✅ **Клиенты используют API/events** — REST API с OpenAPI docs, event stream с cursor
- ✅ **Повтор запроса не дублирует опасное действие** — идемпотентность через `request_id` в событиях
- ✅ **Пропущенные события восстанавливаются** — cursor-based pagination, sequence per session
- ✅ **Policy применяется на сервере** — валидация в SessionManager, не в системном промпте

## Проверка реализации

### Архитектура
- [x] FastAPI приложение с OpenAPI docs
- [x] SQLAlchemy модели для всех сущностей
- [x] Alembic миграции
- [x] Structured logging с редактированием секретов
- [x] Pydantic schemas для валидации

### Session Manager
- [x] Создание сессии с событием
- [x] Lease management с epoch
- [x] Heartbeat с валидацией
- [x] Atomic lease transfer
- [x] Idempotency через request_id
- [x] Audit trail

### API
- [x] Health check
- [x] Projects CRUD
- [x] Machines CRUD
- [x] Sessions lifecycle
- [x] Event stream с pagination
- [x] Error handling

### Testing
- [x] Integration tests покрывают основные сценарии
- [x] Lease validation
- [x] Idempotency
- [x] Event pagination

### Documentation
- [x] Setup инструкции
- [x] API документация
- [x] Архитектурные решения
- [x] Integration notes

## Архитектурные решения

### 1. Transactional Outbox для событий

**Проблема:** Как гарантировать что события записываются атомарно с изменениями состояния?

**Решение:** Events таблица в той же БД, запись в одной транзакции. Background processor (в будущем) будет отправлять события наружу.

**Преимущества:**
- Атомарность
- События никогда не теряются
- Простая реализация

### 2. Monotonic lease_epoch для lease validation

**Проблема:** Как отличить stale lease от current?

**Решение:** Монотонный счётчик `lease_epoch`, инкрементируется при каждом transfer. Heartbeat и операции требуют текущий epoch.

**Преимущества:**
- Простая проверка: `session.lease_epoch == provided_epoch`
- Нет race conditions
- Явная версионность владения

### 3. Idempotency через request_id в payload

**Проблема:** Как предотвратить дублирование опасных операций при retry?

**Решение:** Client передаёт `request_id`, ищем его в последних событиях сессии. Если найден — возвращаем текущее состояние без действия.

**Преимущества:**
- Не нужна отдельная таблица request_id
- Работает для retry в разумных временных рамках
- Автоматическая очистка (события старше N не проверяются)

**Ограничения:**
- Проверяем только последние 100 событий (настраивается)
- Для долгоживущих sessions может потребоваться отдельная таблица

### 4. Cursor-based pagination для событий

**Проблема:** Как клиенты получают новые события?

**Решение:** Sequence number per session, client передаёт cursor = последний полученный sequence.

**Преимущества:**
- Пропущенные события восстанавливаются
- Нет проблем с добавлением событий во время чтения
- Эффективные индексы

### 5. Secrets redaction в логах

**Проблема:** Как не логировать секреты?

**Решение:** Structlog processor ищет чувствительные ключи (password, token, api_key) и заменяет значения на `***REDACTED***`.

**Покрытие:**
- Dict keys
- String values с паттернами `Bearer `, `token=`, etc.
- Работает на всех уровнях вложенности

## Интеграция с Phase 4

Phase 4 bash scripts (`scripts/session_transfer.sh`) будут вызывать этот API:

1. **Создание сессии:** `POST /api/v1/sessions` при старте на машине
2. **Transfer protocol:**
   - Phase 1: `POST /sessions/{id}/transfer` для инициации
   - Phases 2-6: Bash логика (git, export, validation)
   - Phase 7: API автоматически инкрементирует lease_epoch
3. **Heartbeat:** Периодический `POST /sessions/{id}/heartbeat` для keep-alive
4. **Events:** `GET /sessions/{id}/events` для координации между машинами

## Известные ограничения

### 1. Provider/Account/Backend — пока строки

В фазе 6 станут foreign keys к соответствующим таблицам. Сейчас можно передать любое значение.

### 2. Request ID idempotency window

Проверяем только последние 100 событий. Для долгих сессий с большим количеством событий может потребоваться отдельная таблица `processed_requests` с TTL.

### 3. Event delivery

Сейчас только pull (GET /events). В будущем можно добавить:
- WebSocket для push
- Webhook notifications
- Message queue integration

### 4. Authentication/Authorization

Пока нет. Actor захардкожен как "api". В будущем:
- API keys per machine
- OAuth2 для пользователей
- Role-based access control

### 5. SQLite в тестах vs PostgreSQL в production

Enum types ведут себя по-разному. Тесты могут пройти на SQLite но упасть на PostgreSQL. Для CI лучше использовать PostgreSQL test database.

## Следующие шаги (Phase 6+)

1. **Provider Registry** (Phase 6)
   - Таблицы providers, accounts, backends, credential_refs
   - Foreign keys в logical_sessions
   - Secrets management через keyring

2. **Runtime Adapters** (Phase 9)
   - Adapter interface
   - OpenCode adapter
   - Claude Code CLI adapter (fallback)
   - Lifecycle management

3. **Policy Engine** (Phase 7)
   - Whitelist validation
   - Tool permissions
   - Budget checks

4. **Usage Tracking** (Phase 8)
   - Usage records с source/confidence
   - Budget enforcement
   - Alerts

5. **Telegram Gateway** (Phase 10)
   - Bot integration
   - Notifications
   - Remote control

## Ссылки

- Спецификация: `docs/src/05_Архитектура_и_модель_данных_оркестратора.md`
- Phase 4 (Session Transfer): `docs/work/phase_4/`
- OpenAPI docs: `http://localhost:8000/docs` (после запуска)

## Статус

**Фаза 5: ✅ Завершена**

Все критерии приёмки выполнены. Базовый оркестратор готов к интеграции с Phase 4 bash scripts и дальнейшему развитию в фазах 6-10.
