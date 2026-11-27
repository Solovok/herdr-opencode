# Структура документации проекта

## Правила организации документов

### 📁 Основная структура

```
doc/
├── src/              # Спецификации проекта (READ-ONLY, авторитетные)
│   ├── 00_*.md       # Нумерованные спецификации
│   └── ...
├── work/             # Рабочие документы по фазам
│   ├── phase_1/      # Документы Фазы 1
│   │   ├── runbook.md
│   │   ├── status.md
│   │   └── results.md
│   ├── phase_2/      # Документы Фазы 2
│   └── ...
└── runbooks/         # Операционные runbooks
    ├── add-machine.md
    └── troubleshooting.md
```

### 📋 Правила

1. **НЕ плодить документы в корне проекта**
   - Рабочие документы → `docs/work/phase_X/`
   - Runbooks → `docs/runbooks/`
   - Анализы → `docs/work/`

2. **Корень проекта только для:**
   - `README.md` — обзор проекта
   - `CLAUDE.md` — руководство для Claude Code
   - `DEVELOPMENT.md` — правила разработки
   - `PLAN.md` — общий план (ссылка на детали в doc/work/)
   - `.gitignore`, `.env.example` — конфигурация

3. **Спецификации в doc/src/**
   - READ-ONLY
   - Авторитетные источники требований
   - Не редактировать без согласования

4. **Рабочие документы по фазам**
   - `docs/work/phase_X/runbook.md` — чек-лист фазы
   - `docs/work/phase_X/status.md` — текущий статус
   - `docs/work/phase_X/results.md` — итоги после завершения
   - `docs/work/phase_X/user_tasks.md` — задачи для пользователя (sudo и т.п.)

5. **Naming convention**
   - Используй lowercase с подчёркиваниями: `phase_1`, `user_tasks`
   - Даты в формате: `YYYY-MM-DD`
   - Никаких пробелов в именах файлов

## Текущая структура

### Корень (минимум)
- README.md
- CLAUDE.md
- DEVELOPMENT.md
- PLAN.md

### doc/src/ (спецификации)
- 00-11: Полные спецификации системы

### doc/work/
- phase_1/ — текущая фаза
  - runbook.md
  - status.md
  - initialization_report.md
  - analysis.md
  - user_tasks.md (создаётся по мере работы)

### doc/runbooks/
- (будут созданы после Фазы 1)

## История изменений

- 2026-10-18: Создана структура, перенесены документы Фазы 1
