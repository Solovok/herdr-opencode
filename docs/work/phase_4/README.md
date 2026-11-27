# Session Transfer Implementation (Phase 4)

## Status: ✅ COMPLETE

Реализован кооперативный протокол переноса сессий между машинами по спецификации 04.

## Реализованные компоненты

### 1. Базовая инфраструктура (lib/)

**session_db.sh** — управление записями сессий в JSON
- Создание, чтение, обновление сессий
- Атомарная смена статуса
- Хранение в `~/.herdr-opencode/sessions/`

**lease_manager.sh** — управление lease (владение сессией)
- Монотонный счётчик `lease_epoch`
- Атомарный захват и передача
- Проверка валидности lease через epoch

**audit_log.sh** — структурированный аудит
- JSON Lines формат в `~/.herdr-opencode/audit/`
- event_id, timestamp, actor, metadata
- Специализированные функции для lease событий

### 2. Вспомогательные модули (lib/)

**git_checkpoint.sh** — Git управление при переносе
- Автокоммит изменений с описанием transfer
- Push в remote
- Проверка статуса и branch

**opencode_transcript.sh** — экспорт/импорт истории диалога
- Обёртка вокруг `opencode export` и `opencode import`
- Проверка на утечку секретов (базовая проверка ключевых слов)
- Sanitized экспорт

**target_validation.sh** — предполётная проверка целевой машины
- Проверка commit существует и соответствует SHA
- Проверка зависимостей (git, jq, opencode)
- Проверка backend доступности
- Проверка рабочей директории чистая

### 3. Основной оркестратор (scripts/)

**session_transfer.sh** — полный цикл переноса сессии

#### Фазы протокола

**Фаза 1: transfer_prepare** — подготовка
- Генерация transfer_id
- Установка статуса `transfer_preparing`
- Аудит начала переноса

**Фаза 2: transfer_wait_safe_point** — ожидание безопасной точки
- Проверка что нет активных tool calls
- Проверка что агент завершил turn
- (В MVP — предполагается вызов в безопасной точке)

**Фаза 3: transfer_git_checkpoint** — Git чекпоинт
- Коммит всех изменений
- Push в remote
- Сохранение commit SHA

**Фаза 4: transfer_export_transcript** — экспорт истории
- Экспорт через OpenCode
- Sanitization секретов
- Сохранение transcript файла

**Фаза 5: transfer_validate_target** — валидация целевой машины
- Проверка commit доступен
- Проверка зависимостей
- Проверка backend
- Проверка clean working directory

**Фаза 6: transfer_import_transcript** — импорт на целевой машине
- Checkout нужного commit
- Импорт transcript
- Восстановление контекста

**Фаза 7: transfer_commit** — атомарная передача lease
- Инкремент lease_epoch
- Смена owner_machine_id
- Установка статуса `running`
- Финальный аудит

#### Оркестровка

**transfer_execute_source** — полный цикл на стороне источника
- Запускает фазы 1-4
- Возвращает transfer package (transfer_id, commit_sha, transcript_file)

**transfer_execute_target** — полный цикл на стороне приёмника
- Запускает фазы 5-7
- Завершает перенос

**transfer_abort** — отмена переноса
- Установка статуса `transfer_failed`
- Аудит причины отмены

## Использование

### На машине-источнике:

```bash
./scripts/session_transfer.sh source \
  <session_id> \
  <target_machine_id> \
  <project_dir> \
  <runtime_session_id> \
  [initiator]
```

Возвращает JSON с transfer package:
```json
{
  "transfer_id": "xfer-1234567890-12345",
  "commit_sha": "abc123...",
  "transcript_file": "/tmp/transfers/session-id.json",
  "session_id": "session-id",
  "status": "ready_for_target"
}
```

### На целевой машине:

```bash
./scripts/session_transfer.sh target \
  <session_id> \
  <project_dir> \
  <transcript_file> \
  [this_machine_id]
```

### Отмена переноса:

```bash
./scripts/session_transfer.sh abort <session_id> "причина"
```

## Тестирование

### Unit тесты (tests/)

**test_infrastructure.sh** — базовая инфраструктура
- session_db: создание, чтение, обновление
- lease_manager: захват, передача, проверка
- audit_log: создание, query, фильтры

**test_session_transfer.sh** — интеграционные тесты
- Git checkpoint и push
- Git status summary
- Target validation с commit
- Transfer prepare
- Transfer git checkpoint

### Запуск тестов:

```bash
./tests/test_infrastructure.sh
./tests/test_session_transfer.sh
```

Все тесты проходят (✓ PASS).

## Структура данных

### Session record:

```json
{
  "session_id": "unique-id",
  "project_id": "project-name",
  "owner_machine_id": "machine-hostname",
  "lease_epoch": 1,
  "status": "running",
  "runtime_session_id": "opencode-session-id",
  "backend_id": "anthropic-api",
  "provider_id": "anthropic",
  "account_id": "account-name",
  "model_id": "claude-opus-5-5",
  "created_at": "2026-10-22T...",
  "updated_at": "2026-10-22T...",
  "transfer_id": null,
  "transfer_target": null,
  "transfer_commit_sha": null,
  "transfer_transcript_file": null
}
```

### Audit record:

```json
{
  "event_id": "uuid",
  "timestamp": "2026-10-22T...",
  "event_type": "session.transfer_preparing",
  "entity_id": "session-id",
  "actor": "user-or-system",
  "metadata": {
    "transfer_id": "xfer-...",
    "source_machine": "machine1",
    "target_machine": "machine2"
  }
}
```

## Ограничения MVP

1. **Safe point detection** — в MVP предполагается что caller вызывает в безопасной точке
2. **Rollback** — нет автоматического rollback при failure (source остаётся owner)
3. **Network failure handling** — базовая обработка (retry нет)
4. **Secret detection** — простая проверка по ключевым словам
5. **Hardware requirements** — не проверяются (reserved для P2)

## Зависимости

Требуются на обеих машинах:
- bash 4.0+
- git
- jq
- opencode v2
- uuidgen (обычно в util-linux)

## Следующие шаги (не в рамках Phase 4)

- Provider/Account registry (Phase 6)
- Model router и policy engine (Phase 7)
- Usage tracking (Phase 8)
- API/subscription backends (Phase 9)
- Telegram gateway (Phase 10)

## Файлы

```
lib/
  session_db.sh          # Session записи
  lease_manager.sh       # Lease управление
  audit_log.sh           # Аудит
  git_checkpoint.sh      # Git helpers
  opencode_transcript.sh # OpenCode wrapper
  target_validation.sh   # Валидация целевой машины

scripts/
  session_transfer.sh    # Основной оркестратор

tests/
  test_framework.sh      # Test helpers
  test_infrastructure.sh # Unit тесты
  test_session_transfer.sh # Integration тесты
```

## Критерии приёмки Phase 4

✅ Фазы 1-7 реализованы согласно 04_Протокол_переноса_сессий.md
✅ Git checkpoint с автокоммитом и push
✅ OpenCode transcript export/import
✅ Target validation (commit, deps, backend, clean dir)
✅ Atomic lease transfer через lease_epoch
✅ Структурированный audit trail
✅ Unit и integration тесты проходят
✅ Документация создана

Phase 4 завершена.
