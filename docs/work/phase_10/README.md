> **Статус:** Phase 10 завершена и развёрнута на `gateway-host` (webhook через
> `gateway.example.com` → Tailscale; исходящие — через локальный Xray). Этот файл и
> чек-лист ниже — исторические материалы ручного тестирования. Актуальный
> статус: `STATUS.md`, инструкции: `QUICK_START.md`.

# Phase 10: Manual Testing

Этап ручного тестирования Telegram Bot Gateway.

## 📋 Документы

### [QUICK_START.md](./QUICK_START.md)
**Начните отсюда!**

Инструкция по запуску и первичной настройке для локального тестирования:
- Как запустить Orchestrator и Gateway
- Как подключить Telegram бота
- Первая проверка работоспособности
- Troubleshooting типичных проблем

### [manual_testing_checklist.md](./manual_testing_checklist.md)
**Основной чек-лист для тестирования.**

150+ пунктов проверок, сгруппированных по категориям:
- Базовые функции бота
- UI/UX и навигация
- Многошаговые операции (создание сессии)
- Уведомления (budget alerts, permission requests, etc.)
- Security и rate limiting
- API integration
- Error handling
- Stress testing

Каждый пункт содержит:
- Что проверить (checkbox)
- Детальные шаги воспроизведения
- Ожидаемое поведение

---

## 🚀 Быстрый старт

```bash
# 1. Перейти в gateway
cd /opt/herdr-opencode/src/gateway

# 2. Проверить статус
./check_bot.sh

# 3. Если webhook установлен — удалить
# (команда будет показана в выводе check_bot.sh)

# 4. Запустить Gateway
./run_gateway.sh

# 5. Открыть Telegram и написать боту /start
```

---

## 🧪 Процесс тестирования

1. **Подготовка** → прочитать `QUICK_START.md`
2. **Setup** → запустить Orchestrator и Gateway
3. **Проверка** → запустить `check_bot.sh`
4. **Тестирование** → открыть `manual_testing_checklist.md` и проходить по порядку
5. **Фиксация багов** → записывать в раздел "Bugs Found" чек-листа

---

## 📂 Структура

```
phase_10/
├── README.md                         # Этот файл
├── QUICK_START.md                    # Инструкция по запуску
├── manual_testing_checklist.md       # Основной чек-лист
└── (будущие файлы)
    ├── test_results_YYYY-MM-DD.md   # Результаты тестирования
    ├── bugs_summary.md               # Сводка найденных багов
    └── screenshots/                  # Скриншоты из Telegram
```

---

## ✅ Критерии завершения Phase 10

- [ ] Пройдено 100% чек-листа (все ~150 пунктов проверены)
- [ ] Найденные баги задокументированы
- [ ] Critical и High severity баги исправлены
- [ ] Повторное тестирование исправленных багов
- [ ] Создан итоговый отчёт

---

## 🐛 Что делать при обнаружении бага

1. **Воспроизвести** — убедиться что баг стабильно воспроизводится
2. **Задокументировать** в разделе "Bugs Found" чек-листа:
   - Описание
   - Шаги воспроизведения
   - Ожидаемое поведение
   - Фактическое поведение
   - Severity (Critical/High/Medium/Low)
3. **Сделать скриншот** (если применимо)
4. **Проверить логи** — з��писать релевантные строки из gateway.log
5. **Продолжить** тестирование дальше

---

## 📊 Severity Guidelines

**Critical:**
- Бот не запускается
- Невозможно использовать основные функции
- Потеря данных
- Security breach

**High:**
- Важная функция не работает
- Обходной путь сложный или неудобный
- Влияет на большинство пользователей

**Medium:**
- Функция работает с ограничениями
- Есть простой обходной путь
- Влияет на часть пользователей

**Low:**
- Косметические проблемы
- Редкие edge cases
- Минимальное влияние на UX

---

## 🔗 Связанные документы

- [Architecture](../../architecture/) — архитектура системы
- [Phase 9 Plan](../phase_9/phase_9_plan.md) — план Phase 9 (реализация)
- [Gateway Code](../../../src/gateway/) — исходный код Gateway
- [Orchestrator Code](../../../src/orchestrator/) — исходный код Orchestrator

---

## 🛠 Полезные команды

```bash
# Проверить статус бота
./check_bot.sh

# Запустить Gateway
./run_gateway.sh

# Удалить webhook
TOKEN=$(cat ~/.config/herdr-gateway/telegram-bot.token)
curl -X POST "https://api.telegram.org/bot${TOKEN}/deleteWebhook?drop_pending_updates=true"

# Посмотреть логи
tail -f ~/.local/share/herdr-gateway/gateway.log | jq .

# Проверить что Gateway запущен
pgrep -f "python.*gateway.main"

# Остановить Gateway
pkill -f "python.*gateway.main"

# Очистить state DB (fresh start)
rm ~/.local/share/herdr-gateway/state.db
```

---

**Готовы начать? → Откройте [QUICK_START.md](./QUICK_START.md)** 🚀
