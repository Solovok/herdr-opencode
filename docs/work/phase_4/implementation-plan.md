# Фаза 4: План реализации кооперативного переноса сессий

**Статус:** в разработке  
**Дата начала:** 2026-10-22

## Цель

Реализовать безопасный перенос AI-сессий между машинами без потери контекста и без дублирования исполнения.

## Архитектурное решение

**Минималистичный подход:** не поднимать полный оркестратор с PostgreSQL и REST API на этом этапе. Достаточно:

1. **Файловая БД сессий** (JSON/SQLite) для хранения метаданных и lease_epoch
2. **CLI-команды** для управления переносом
3. **Git как source of truth** для кода
4. **OpenCode export/import** для контекста
5. **Bash-скрипты** для оркестрации протокола

Полный оркестратор с API откладывается до фазы 5, когда появятся provider registry, usage tracking и policy engine.

## Компоненты

```
scripts/
  session/
    create.sh              # Создать логическую сессию
    status.sh              # Показать статус сессии
    transfer-prepare.sh    # Подготовка к переносу (source)
    transfer-validate.sh   # Валидация на target
    transfer-commit.sh     # Атомарная передача lease
    list.sh                # Список сессий
    
lib/
  session_db.sh           # Работа с файловой БД сессий
  git_checkpoint.sh       # Git commit/push с проверками
  opencode_export.sh      # Wrapper для экспорта OpenCode
  opencode_import.sh      # Wrapper для импорта OpenCode
  lease_manager.sh        # Управление lease_epoch
  audit_log.sh            # Аудит-логирование
  
data/
  sessions/               # БД сессий (JSON файлы)
    <logical_session_id>.json
  audit/                  # Audit trail
    <YYYY-MM-DD>.jsonl
```

## Этапы реализации

### 4.1. Базовая инфраструктура (1-2 часа)

- [x] Создать структуру директорий
- [ ] Реализовать session_db.sh (CRUD для JSON)
- [ ] Реализовать lease_manager.sh (epoch validation)
- [ ] Реализовать audit_log.sh
- [ ] Базовые тесты

### 4.2. Git checkpoint (30 мин)

- [ ] git_checkpoint.sh: проверка dirty state, commit, push
- [ ] Проверка upstream и конфликтов
- [ ] Тесты на чистом/грязном репозитории

### 4.3. OpenCode wrappers (1 час)

- [ ] Изучить команды экспорта OpenCode (transcript)
- [ ] opencode_export.sh: экспорт + проверка секретов
- [ ] opencode_import.sh: импорт + верификация
- [ ] Тесты экспорта/импорта

### 4.4. Session lifecycle (1 час)

- [ ] create.sh: создание логической сессии
- [ ] status.sh: текущий статус и владелец
- [ ] list.sh: список активных сессий
- [ ] Привязка к OpenCode runtime_session_id

### 4.5. Transfer protocol (2-3 часа)

- [ ] transfer-prepare.sh (source):
  - Проверка safe point (нет активных tool calls)
  - Git checkpoint
  - Экспорт transcript
  - Блокировка новых команд
  - Генерация transfer package
  
- [ ] transfer-validate.sh (target):
  - Git fetch/checkout SHA
  - Проверка зависимостей
  - Проверка tools/hardware
  - Проверка backend/model доступности
  - Dry-run импорта transcript
  
- [ ] transfer-commit.sh (coordinator):
  - Атомарное увеличение lease_epoch
  - Смена owner_machine_id
  - Запуск импорта на target
  - Остановка source до подтверждения
  - Audit запись

### 4.6. Integration тесты (1-2 часа)

- [ ] Тест успешного переноса между двумя panes Herdr
- [ ] Тест отката при ошибке валидации
- [ ] Тест невозможности двойного запуска
- [ ] Тест потери связи
- [ ] Тест устаревшего lease_epoch

### 4.7. Документация (30 мин)

- [ ] Обновить CLAUDE.md
- [ ] Руководство пользователя
- [ ] Troubleshooting guide

## Критерии приёмки

✅ Команда `./scripts/session/transfer-prepare.sh <session-id> <target-machine>` готовит перенос  
✅ Команда `./scripts/session/transfer-commit.sh <transfer-id>` завершает перенос атомарно  
✅ Невозможно запустить два runtime одной сессии одновременно  
✅ При ошибке до commit source остаётся владельцем  
✅ Контекст восстанавливается на target через OpenCode import  
✅ Аудит содержит: инициатора, timestamp, source/target, SHA, runtime IDs, результат  
✅ Тесты проходят на реальном Herdr с двумя panes

## Отложено

- Полный REST API оркестратора (фаза 5)
- PostgreSQL БД (фаза 5)
- Telegram Gateway интеграция (фаза 10)
- Автоматическая маршрутизация (фаза 7)
- Policy engine (фаза 7)

## Риски

1. **OpenCode может не поддерживать export/import транскриптов** → fallback на резюме через API
2. **Safe point detection сложнее, чем кажется** → начать с manual pause
3. **Атомарность при файловой БД** → использовать file locking или переход на SQLite
4. **Herdr может не сохранять связь pane → machine** → добавить machine_id в конфигурацию pane

## Начало работы

Запускаю реализацию с 4.1: базовая инфраструктура.
