# Правила разработки

Этот документ определяет процессы, стандарты и практики для разработки herdr-opencode.

## Принципы

### 1. Спецификации — источник истины

Все документы в `docs/src/` являются **авторитетными и неизменяемыми**. Они описывают требования, архитектуру и ограничения системы.

- ✅ Читать и следовать спецификациям при реализации
- ✅ Обсуждать изменения требо��аний перед модификацией спецификаций
- ❌ Не править спецификации без явного согласования
- ❌ Не реализовывать функции, противоречащие спецификациям

### 2. Git workflow

#### Коммиты

**Правило одного коммита:** В рамках одного сеанса работы делать ТОЛЬКО ОДИН коммит перед финальным отчётом о завершении.

❌ **НЕ ДЕЛАТЬ:**
```bash
# Плохо: коммит после каждого файла
git commit -m "добавлен модуль A"
git commit -m "добавлен модуль B"  
git commit -m "обновлена документация"
git commit -m "исправлена опечатка"
```

✅ **ДЕЛАТЬ:**
```bash
# Все изменения в одном коммите
git add -A
git commit -m "feat: реализован Session Manager

- Добавлен API для управления сессиями
- Реализован lease protocol
- Добавлены unit тесты
- Обновлена документация"
```

#### Формат сообщений коммитов

Используем conventional commits:

```
<type>(<scope>): <subject>

<body>

<footer>
```

**Types:**
- `feat` — новая функция
- `fix` — исправление бага
- `refactor` — рефакторинг без изменения функциональности
- `test` — добавление или изменение тестов
- `docs` — изменения в документации
- `chore` — изменения инфраструктуры, зависимостей
- `security` — исправления безопасности

**Примеры:**

```
feat(orchestrator): реализован protocol переноса сессий

- Добавлен transfer_id и состояния переноса
- Реализована валидация на target машине
- Добавлена atomic передача lease с lease_epoch
- Написаны integration тесты для failure scenarios

Refs: doc/src/04_Кооперативный_перенос_сессий.md
```

```
fix(adapters): предотвращена утечка credentials в логах

- Редактирование секретов в error messages
- Фильтрация environment variables при логировании
- Проверка transcript на наличие токенов перед экспортом

Security: предотвращает утечку API keys
```

#### Ветки

- `main` — стабильная ветка, только проверенный код
- `develop` — интеграционная ветка
- `feature/<name>` — разработка функций
- `fix/<name>` — исправление багов
- `refactor/<name>` — рефакторинг

Всегда работать в отдельных ветках, мержить через pull request.

### 3. Безопасность — приоритет #1

#### Секреты

❌ **НИКОГДА:**
- В Git
- В логах приложения
- В transcript или export данных
- В Telegram сообщениях
- В error messages полностью
- В environment variables процесса, доступных через `/proc`
- В SharedArtifacts или build-info.txt

✅ **ВСЕГДА:**
- Использовать system keyring или secret manager
- Редактировать секреты в логах (показывать только первые/последние символы)
- Проверять transcript перед экспортом на наличие токенов
- Использовать минимально необходимые права доступа
- Шифровать резервные копии, содержащие credential references

#### Проверка перед коммитом

```bash
# Проверить наличие секретов
git diff --cached | grep -i -E '(api[_-]?key|secret|token|password|credential)'

# Проверить .gitignore
cat .gitignore | grep -E '(\.env|credentials|secrets|\.key)'
```

### 4. Тестирование обязательно

Каждая функция должна иметь тесты:

```
tests/
  unit/                    # Изолированные unit тесты
    orchestrator/
    adapters/
    providers/
  contract/                # Contract тесты для адаптеров
    opencode_adapter_test.py
    provider_adapter_test.py
  integration/             # End-to-end тесты
    session_transfer_test.py
    multi_machine_test.py
  fixtures/                # Тестовые данные
  mocks/                   # Mock объекты
```

#### Требования к тестам

**Unit тесты:**
- Быстрые (< 100ms каждый)
- Изолированные (без внешних зависимостей)
- Покрывают граничные случаи и ошибки
- Проверяют idempotency где применимо

**Contract тесты:**
- Проверяют соответствие адаптера контракту
- Версионируются вместе с адаптером
- Проверяют все операции: supported и unsupported
- Проверяют редактирование секретов

**Integration тесты:**
- Проверяют взаимодействие компонентов
- Используют реальные (но тестовые) credentials
- Проверяют failure scenarios
- Требуют очистки после выполнения

**Failure injection тесты:**
- Обрыв сети
- Недоступность БД
- Частичная синхронизация
- Устаревший lease_epoch
- Двойные запросы (idempotency)

### 5. Код — читаемый и поддерживаемый

#### Стиль кода

- Следовать стилю языка (PEP8 для Python, ESLint для JS/TS)
- Значимые имена переменных и функций
- Функции делают одно дело
- Комментарии объясняют "почему", не "что"
- Структурированное логирование

#### Структура модулей

```python
"""
Краткое описание модуля.

Этот модуль реализует [функцию] согласно спецификации
doc/src/XX_название.md
"""

# stdlib imports
import os
import json

# third-party imports
import requests
from typing import Optional, Dict

# local imports
from ..shared.types import SessionId, LeaseEpoch
from ..shared.errors import LeaseViolationError

# Constants
DEFAULT_TIMEOUT = 30

# Module code...
```

#### Обработка ошибок

```python
# Явные ошибки, не silent failures
try:
    result = provider.authenticate(credential)
except AuthenticationError as e:
    logger.error("Authentication failed", 
                 provider=provider_id,
                 account=account_id,
                 error=redact_secret(str(e)))
    raise SessionAuthError(
        f"Cannot start session: {provider_id} authentication failed"
    ) from e

# Никогда не проглатывать ошибки молча
# Никогда: except: pass
```

#### Логирование

```python
import logging
import structlog

logger = structlog.get_logger(__name__)

# Структурированные логи
logger.info("session_started",
            logical_session_id=session_id,
            owner_machine=machine_id,
            lease_epoch=epoch,
            provider=provider_id,
            model=model_id)

# Редактирование секретов
def redact_credential(cred: str) -> str:
    """Показать только первые 4 и последние 4 символа."""
    if len(cred) <= 8:
        return "***"
    return f"{cred[:4]}...{cred[-4:]}"
```

### 6. API Design

#### RESTful принципы

```
GET    /resources           # Список
POST   /resources           # Создание
GET    /resources/{id}      # Чтение
PUT    /resources/{id}      # Полное обновление
PATCH  /resources/{id}      # Частичное обновление
DELETE /resources/{id}      # Удаление

POST   /resources/{id}/action  # Действие над ресурсом
```

#### Idempotency

Для опасных операций использовать idempotency keys:

```json
POST /sessions/abc123/transfer
{
  "request_id": "req_unique_uuid",
  "target_machine_id": "laptop",
  "reason": "moving to machine with hardware access"
}
```

Повторный запрос с тем же `request_id` возвращает результат первого запроса, не выполняет действие повторно.

#### Версионирование

API версионируется через URL:

```
/v1/sessions
/v1/providers
```

Обратная совместимость в пределах одной мажорной версии.

#### Response format

```json
{
  "data": {
    "id": "session_123",
    "status": "running",
    ...
  },
  "meta": {
    "timestamp": "2026-10-18T12:00:00Z",
    "version": "v1"
  }
}
```

Ошибки:

```json
{
  "error": {
    "code": "LEASE_VIOLATION",
    "message": "Session session_123 is owned by machine desktop (epoch 5)",
    "details": {
      "current_owner": "desktop",
      "current_epoch": 5,
      "requested_epoch": 3
    }
  },
  "meta": {
    "timestamp": "2026-10-18T12:00:00Z",
    "request_id": "req_abc"
  }
}
```

### 7. База данных

#### Миграции

Версионированные, необратимые миграции:

```
migrations/
  001_initial_schema.sql
  002_add_lease_epoch.sql
  003_add_usage_records.sql
  ...
```

Каждая миграция:
- Имеет номер версии
- Идемпотентна (можно запускать повторно)
- Включает `up` и `down` части
- Тестируется на реальных данных

#### Схема

```sql
-- Использовать явные типы
CREATE TABLE logical_sessions (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL REFERENCES projects(id),
    status VARCHAR(50) NOT NULL,
    owner_machine_id VARCHAR(100) NOT NULL,
    lease_epoch BIGINT NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Индексы для частых запросов
CREATE INDEX idx_sessions_owner ON logical_sessions(owner_machine_id);
CREATE INDEX idx_sessions_status ON logical_sessions(status);

-- Constraints для целостности
ALTER TABLE logical_sessions 
    ADD CONSTRAINT chk_lease_epoch_positive 
    CHECK (lease_epoch > 0);
```

### 8. События и аудит

#### Transactional Outbox

События записываются в той же транзакции, что и изменение состояния:

```python
async def transfer_session(session_id: SessionId, 
                           target_machine: MachineId) -> TransferResult:
    async with db.transaction() as tx:
        # 1. Изменить состояние
        await tx.execute("""
            UPDATE logical_sessions 
            SET status = 'transfer_preparing',
                owner_machine_id = $1,
                lease_epoch = lease_epoch + 1
            WHERE id = $2
        """, target_machine, session_id)
        
        # 2. Записать событие в outbox
        await tx.execute("""
            INSERT INTO event_outbox (event_id, session_id, type, payload)
            VALUES ($1, $2, 'session.transfer_started', $3)
        """, event_id, session_id, payload)
        
        # 3. Commit транзакции
        await tx.commit()
    
    # 4. Обработать outbox асинхронно
    await event_processor.process_outbox()
```

#### Аудит критичных операций

```python
async def audit_log(action: str, session_id: SessionId, 
                    details: Dict, actor: str):
    """Записать аудит критичного действия."""
    await db.execute("""
        INSERT INTO audit_log 
        (action, session_id, actor, details, timestamp)
        VALUES ($1, $2, $3, $4, NOW())
    """, action, session_id, actor, json.dumps(details))
```

Аудируются:
- Создание/удаление сессий
- Передача lease
- Смена provider/account/backend
- Approve/deny permissions
- Публикация артефактов
- Критичные ошибки

### 9. Документация кода

#### Docstrings

```python
def transfer_session(
    session_id: SessionId,
    target_machine: MachineId,
    request_id: RequestId
) -> TransferResult:
    """
    Перенести логическую сессию на другую машину.
    
    Выполняет кооперативный перенос согласно протоколу из
    doc/src/04_Кооперативный_перенос_сессий.md
    
    Args:
        session_id: ID логической сессии для переноса
        target_machine: ID целевой машины
        request_id: Idempotency key для безопасного повтора
        
    Returns:
        TransferResult с новым lease_epoch и runtime_session_id
        
    Raises:
        SessionNotFoundError: Сессия не существует
        LeaseViolationError: Текущая машина не владеет lease
        TargetValidationError: Target машина не готова
        TransferInProgressError: Перенос уже выполняется
        
    Note:
        Функция блокирующая и может занять до 2 минут для
        экспорта/импорта transcript. Для длительных операций
        использовать async версию.
    """
    # Implementation...
```

#### README в модулях

Каждый основной модуль имеет README:

```
src/orchestrator/README.md
src/adapters/README.md
src/providers/README.md
```

Описывают:
- Назначение модуля
- Основные компоненты
- Точки расширения
- Примеры использования

### 10. Зависимости

#### Управление зависимостями

```toml
# pyproject.toml
[tool.poetry.dependencies]
python = "^3.11"
structlog = "^24.1.0"
psycopg = {extras = ["binary"], version = "^3.1.0"}

[tool.poetry.dev-dependencies]
pytest = "^8.0.0"
pytest-asyncio = "^0.23.0"
mypy = "^1.8.0"
```

#### Принципы

- Минимум зависимостей
- Фиксированные версии в production
- Регулярные обновления для security patches
- Проверка лицензий зависимостей

### 11. Performance

#### Оптимизация

- Измерять перед оптимизацией
- Кэшировать capabilities провайдеров (с TTL)
- Использовать connection pooling для БД
- Batch операции где возможно
- Асинхронный I/O для внешних запросов

#### Мониторинг

```python
from prometheus_client import Counter, Histogram

session_transfers = Counter(
    'session_transfers_total',
    'Total session transfers',
    ['source_machine', 'target_machine', 'status']
)

transfer_duration = Histogram(
    'session_transfer_duration_seconds',
    'Session transfer duration',
    buckets=[1, 5, 10, 30, 60, 120]
)

@transfer_duration.time()
async def transfer_session(...):
    # Implementation...
    session_transfers.labels(
        source_machine=source,
        target_machine=target,
        status='success'
    ).inc()
```

### 12. Code Review

#### Чек-лист для reviewer

- [ ] Код соответствует спецификации в `docs/src/`
- [ ] Есть unit тесты
- [ ] Секреты не утекают
- [ ] Ошибки обрабатываются явно
- [ ] Логирование структурированное
- [ ] Idempotency для опасных операций
- [ ] Документация обновлена
- [ ] Нет breaking changes без версионирования

#### Pull Request Template

```markdown
## Описание
Краткое описание изменений

## Ссылка на спецификацию
doc/src/XX_название.md

## Тип изменений
- [ ] Новая функция
- [ ] Исправление бага
- [ ] Рефакторинг
- [ ] Документация

## Тесты
- [ ] Unit тесты добавлены/обновлены
- [ ] Integration тесты пройдены
- [ ] Failure scenarios проверены

## Безопасность
- [ ] Секреты не утекают
- [ ] Input validation выполнена
- [ ] Audit logging добавлено (если нужно)

## Чек-лист
- [ ] Код следует стандартам проекта
- [ ] Документация обновлена
- [ ] Changelog обновлён
- [ ] Нет breaking changes (или версия увеличена)
```

## Процесс разработки

### Начало работы над feature

1. Прочитать соответствующую спецификацию в `docs/src/`
2. Создать ветку `feature/<name>`
3. Написать failing тесты
4. Реализовать функцию
5. Убедиться что все тесты проходят
6. Проверить отсутствие секретов
7. Обновить документацию
8. Создать PR

### Обсуждение изменений в спецификациях

Если обнаружена проблема или улучшение в спецификации:

1. Создать issue с описанием проблемы
2. Предложить решение
3. Обсудить с командой
4. Только после согласования обновить спецификацию
5. Затем реализовать

### Release process

1. Создать ветку `release/v1.x.x`
2. Обновить CHANGELOG.md
3. Запустить полный набор тестов
4. Создать tag `v1.x.x`
5. Deploy и мониторинг

## Инструменты

### Рекомендуемые IDE настройки

VSCode `.vscode/settings.json`:

```json
{
  "python.linting.enabled": true,
  "python.linting.pylintEnabled": true,
  "python.formatting.provider": "black",
  "editor.formatOnSave": true,
  "files.exclude": {
    "**/__pycache__": true,
    "**/*.pyc": true
  }
}
```

### Pre-commit hooks

Проект использует **native Git hook без внешних зависимостей и без GitHub
Actions** (GitHub Actions в проекте недоступен/платный):

```bash
./scripts/install-git-hooks.sh
```

Скрипт создаёт `.git/hooks/pre-commit`, который запускает
`scripts/check-secrets.sh` и блокирует коммит при обнаружении секретов.

`.pre-commit-config.yaml` оставлен как альтернатива, если `pre-commit`
установлен вручную. Black/isort автоматически не подключены — форматирование
выполняется IDE или вручную.

### Проверки перед коммитом

```bash
./scripts/check-secrets.sh

cd src/orchestrator && ./venv/bin/python -m pytest tests -q
cd src/gateway && ./venv/bin/python -m pytest tests -q
PYTHONPATH=src:src/orchestrator ./src/orchestrator/venv/bin/python -m pytest tests -q
```

Текущий baseline (2026-11-01): 60 orchestrator, 129 gateway, 117 root
(3 skipped).

## Контакты и поддержка

При вопросах или проблемах:
1. Проверить спецификации в `docs/src/`
2. Проверить существующие issues
3. Создать новый issue с подробным описанием
