# Phase 10: Telegram Gateway - Implementation Plan

**Статус:** планирование  
**Размещение:** домашний сервер (infrastructure role)  
**Webhook:** `https://gateway.example.com/telegram-webhook`

## Обзор

Telegram бот для удалённого мониторинга и управления сессиями через интерактивное меню с InlineKeyboard. Вызывает Orchestrator REST API, не пишет в БД напрямую.

## Конфигурация

### Telegram Bot
- **Username:** (будет создан через @BotFather)
- **Token:** хранится вне репозитория в `~/.config/herdr-gateway/telegram-bot.token` (mode 600)
- **Whitelist User IDs:** `[1000000001]` (Costa)
- **Webhook URL:** `https://gateway.example.com/telegram-webhook`
- **Domain:** `gateway.example.com` (для webhook + future Web UI)

### Orchestrator API
- **Dev:** `http://localhost:8000`
- **Prod:** TBD (см. раздел "Prod Orchestrator API" ниже)

## UI/UX Концепция

### Принципы
1. **Одна редактируемая карточка** вместо ленты сообщений
2. **Иерархическое меню** с InlineKeyboard навигацией
3. **Многошаговый ввод** с автоудалением пользовательских сообщений
4. **Уведомления** как отдельные сообщения с callback buttons
5. **Команды** дублируют кнопки для быстрого доступа

### Главное меню

```
🤖 Herdr Control

📊 Статус системы
🖥 Машины (2 онлайн)
⚡ Сессии (1 активная)
💰 Расходы
🎯 Бюджеты
⚙️ Настройки

Последнее обновление: 14:23
```

### Navigation Tree

```
Главное меню
├── 📊 Статус системы
│   └── (информация + кнопки быстрых действий)
├── 🖥 Машины
│   ├── [Список машин]
│   └── [Детали машины] → [Сессии на машине]
├── ⚡ Сессии
│   ├── [Список сессий]
│   ├── ➕ Новая сессия (многошаговый ввод)
│   └── [Детали сессии]
│       ├── ⏸ Пауза / ▶️ Возобновить
│       ├── 🛑 Остановить
│       ├── 📊 График расходов
│       ├── 💬 Отправить сообщение
│       ├── ✅ Approve / ❌ Deny запросов
│       └── 📜 Последние события
├── 💰 Расходы
│   ├── Сегодня / Вчера / Неделя / Месяц
│   ├── По проектам
│   ├── По моделям
│   └── По аккаунтам
├── 🎯 Бюджеты
│   ├── [Список бюджетов]
│   └── [Детали бюджета]
│       ├── Изменить порог
│       └── История алертов
└── ⚙️ Настройки
    ├── 🔔 Уведомления (вкл/выкл по типам)
    ├── 🕐 Часовой пояс
    └── 🌍 Язык (RU/EN)
```

### Примеры UI Flow

#### 1. Статус системы
```
📊 Статус системы

Машины онлайн: 2/3
Активных сессий: 1
Ожидают действия: 0

Текущая сессия (desktop):
• herdr-opencode
• claude-opus-5-5
• running: "реализовать Phase 10"
• $2.34 / $50 (4.7%)

[⏸ Пауза] [📋 Детали] [🔙 Назад]
```

#### 2. Выбор сессии
```
⚡ Активные сессии

[🟢 sess_abc | desktop | herdr-opencode]
[🟡 sess_def | laptop | client-site (paused)]

[➕ Новая сессия] [🔙 Назад]
```

#### 3. Детали сессии
```
📋 Сессия sess_abc

Машина: desktop
Проект: herdr-opencode
Модель: claude-opus-5-5
Статус: running
Задача: "реализовать Phase 10"

Использовано: $2.34 / $50 (4.7%)
Tokens: 234K in, 89K out

[⏸ Пауза] [🛑 Остановить] [📊 График] [💬 Сообщение] [🔙 Назад]
```

#### 4. Многошаговый ввод (новая сессия)
```
# Шаг 1
➕ Новая сессия
Шаг 1/4: Выберите проект

[herdr-opencode]
[client-site]
[➕ Другой проект...] [❌ Отмена]

↓ выбрал herdr-opencode, карточка обновляется ↓

# Шаг 2
➕ Новая сессия

✅ Проект: herdr-opencode
Шаг 2/4: Выберите машину

[🖥 desktop (онлайн)]
[💻 laptop (онлайн)]
[🌐 server (оффлайн)]

↓ выбрал desktop ↓

# Шаг 3
➕ Новая сессия

✅ Проект: herdr-opencode
✅ Машина: desktop
Шаг 3/4: Выберите модель

[claude-opus-5-5 ($0.015/1K)] ⭐
[claude-sonnet-5-5 ($0.003/1K)]
[gpt-4-turbo ($0.01/1K)]

↓ выбрал opus ↓

# Шаг 4
➕ Новая сессия

✅ Проект: herdr-opencode
✅ Машина: desktop
✅ Модель: claude-opus-5-5
Шаг 4/4: Опишите задачу

[Введите текст...]

↓ пользователь пишет "добавить тесты для gateway" ↓
↓ его сообщение автоматически удаляется ↓

# Финал
➕ Новая сессия

✅ Проект: herdr-opencode
✅ Машина: desktop
✅ Модель: claude-opus-5-5
✅ Задача: "добавить тесты для gateway"

[▶️ Запустить] [✏️ Изменить] [❌ Отмена]

↓ нажал Запустить ↓

✅ Сессия создана

ID: sess_xyz
Статус: running

Буду присылать уведомления о прогрессе.

[📋 Открыть сессию] [🏠 Главное меню]
```

#### 5. Расходы с визуализацией
```
💰 Расходы за сегодня

Всего: $15.66

▓▓▓▓▓▓▓░░░ Anthropic $12.45 (79%)
▓▓░░░░░░░░ OpenAI $3.21 (21%)

[📅 Вчера] [📅 Неделя] [📅 Месяц] [🔙 Назад]

↓ нажал Неделя ↓

💰 Расходы за неделю

Пн ▓▓░ $8.23
Вт ▓▓▓░ $12.45
Ср ▓▓▓▓░ $15.66
Чт ▓░ $4.12
Пт ▓▓▓▓▓░ $19.34
Сб ░ $0.00
Вс ░ $0.00

Всего: $59.80

[По проектам] [По моделям] [🔙 Назад]
```

#### 6. Уведомление (отдельное сообщение)
```
⚠️ Бюджет достиг порога

Проект: herdr-opencode
Использовано: $40.12 / $50.00 (80%)
Сессия: sess_abc на desktop
Модель: claude-opus-5-5

[⏸ Пауза] [💰 Увеличить] [📊 Детали] [✅ ОК]
```

#### 7. Approve/Deny запрос
```
🔐 Требуется разрешение

Сессия: sess_abc (herdr-opencode)
Операция: git push origin master
Риск: запись в защищённую ветку

Команда:
git push origin master

Директория: /home/user/.../herdr-opencode

Request ID: req_xyz123
Истекает через: 4 мин 32 сек

[✅ Разрешить] [❌ Отклонить] [📋 Показать diff]
```

## Архитектура

### Структура проекта
```
src/gateway/
  __init__.py
  main.py                 # Entry point
  bot.py                  # Bot instance, handlers registry
  config.py               # Configuration
  
  menu/
    __init__.py
    builder.py            # MenuBuilder — генерация InlineKeyboard
    cards.py              # Card templates — форматирование карточек
    navigation.py         # Navigation tree — роутинг callback queries
    formatters.py         # Data formatters — Orchestrator → Telegram
  
  state/
    __init__.py
    manager.py            # FSM state manager
    models.py             # State data models (Pydantic)
    storage.py            # SQLite storage для state
  
  handlers/
    __init__.py
    system.py             # /start, главное меню, статус системы
    sessions.py           # Управление сессиями, создание, детали
    machines.py           # Машины, список, детали
    usage.py              # Расходы, графики
    budgets.py            # Бюджеты, алерты
    settings.py           # Настройки пользователя
    permissions.py        # Approve/deny запросов
  
  notifications/
    __init__.py
    sender.py             # Отправка уведомлений
    subscriptions.py      # Подписки пользователей (DB)
    types.py              # Типы уведомлений
  
  client/
    __init__.py
    orchestrator.py       # HTTP client к Orchestrator API
    models.py             # Pydantic models для API responses
  
  utils/
    __init__.py
    security.py           # Редакция секретов
    validation.py         # Валидация ввода
    auth.py               # Проверка whitelist
    rate_limit.py         # Rate limiting
  
  db/
    __init__.py
    session.py            # SQLAlchemy session
    models.py             # DB models (subscriptions, state, event cursors)

tests/
  unit/
    test_menu_builder.py
    test_formatters.py
    test_security.py
    test_validation.py
  integration/
    test_handlers.py
    test_notifications.py
    test_orchestrator_client.py
  contract/
    test_telegram_api.py
    test_orchestrator_api.py

scripts/
  setup-gateway.sh        # Установка и настройка
  manage-gateway.sh  # Управление systemd service
```

### Технологии
- **Python 3.11+**
- **python-telegram-bot v20+** (async)
- **FastAPI** (для webhook endpoint)
- **SQLAlchemy 2.0** (FSM state, subscriptions, event cursors)
- **SQLite** (локальная БД для gateway state)
- **httpx** (HTTP client к Orchestrator)
- **structlog** (structured logging)
- **systemd** (production deployment)

### Компоненты

#### 1. Bot Instance (`bot.py`)
- Инициализация `telegram.Bot` и `Application`
- Регистрация handlers (command, callback_query, message)
- Webhook setup или long-polling
- Error handlers

#### 2. MenuBuilder (`menu/builder.py`)
- Генерация `InlineKeyboardMarkup` по navigation tree
- Поддержка pagination для длинных списков
- Breadcrumb navigation
- Callback data encoding (короткие алиасы для 64-byte limit)

#### 3. CardEditor (`menu/cards.py`)
- Templates для всех типов карточек
- `edit_message_text()` для обновления существующей карточки
- Форматирование данных (таблицы, графики ASCII, эмодзи статусов)

#### 4. StateMachine (`state/manager.py`)
- FSM для многошаговых диалогов
- Хранение контекста: `chat_id → state → data`
- Переходы: `idle → creating_session[project] → [machine] → [model] → [task] → confirm → idle`
- Timeout и cleanup старых состояний

#### 5. OrchestratorClient (`client/orchestrator.py`)
- Все операции через REST API
- Retry logic с exponential backoff
- Timeout handling
- Response validation (Pydantic)
- Error mapping: API errors → user-friendly messages

#### 6. NotificationSender (`notifications/sender.py`)
- Отправка уведомлений подписанным пользователям
- Типы: `budget_alert`, `quota_exhausted`, `session_waiting`, `session_completed`, `session_failed`
- Throttling: не спамить одинаковыми уведомлениями
- Callback buttons для быстрых действий

#### 7. Event Polling
- Background task для polling Orchestrator events
- Cursor-based pagination
- Deduplication по `event_id`
- Reconnect handling с cursor restore
- Dispatch в NotificationSender

#### 8. Security (`utils/security.py`)
- Whitelist проверка `user_id` и `chat_id`
- Редакция секретов в выводе (API keys, tokens, env vars)
- Rate limiting (X requests per minute per user)
- Request ID validation для approve/deny

## Конфигурация

### Config File: `~/.config/herdr-gateway/config.yaml`

```yaml
telegram:
  bot_token: "{file:telegram-bot.token}"  # Из файла или keyring
  webhook:
    enabled: true
    url: "https://gateway.example.com/telegram-webhook"
    listen_host: "0.0.0.0"
    listen_port: 8443
    cert_path: null  # Если используем reverse proxy с Let's Encrypt
    key_path: null
  whitelist_user_ids:
    - 1000000001  # Costa
  rate_limit:
    requests_per_minute: 30
    burst: 10

orchestrator:
  api_url: "http://localhost:8000"  # Dev
  # api_url: "http://home-server.local:8000"  # Prod (см. ниже)
  timeout: 30
  retry:
    max_attempts: 3
    backoff_factor: 2

notifications:
  enabled: true
  types:
    budget_alert: true
    quota_exhausted: true
    session_waiting: true
    session_completed: true
    session_failed: true
    session_transferred: true
  throttle_seconds: 300  # Не повторять одно и то же уведомление чаще

event_polling:
  enabled: true
  interval_seconds: 10
  batch_size: 100

logging:
  level: INFO
  format: json
  file: "/var/log/herdr/gateway.log"
  redact_secrets: true

state:
  storage: "sqlite"
  db_path: "~/.local/share/herdr-gateway/state.db"

ui:
  timezone: "Europe/Moscow"  # UTC+3
  language: "ru"
  date_format: "%d.%m.%Y %H:%M"
```

### Bot Token Storage
```bash
# Option 1: File (recommended для начала)
read -rsp "Bot token: " TOKEN && printf '%s' "$TOKEN" > ~/.config/herdr-gateway/telegram-bot.token
chmod 600 ~/.config/herdr-gateway/telegram-bot.token

# Option 2: System keyring (для prod)
# TBD: использовать тот же метод, что и для provider credentials
```

## Prod Orchestrator API

### Решение: Tailscale

**На всех машинах уже установлен Tailscale** — используем его для доступа к Orchestrator API.

**Плюсы:**
- Уже настроен на всех машинах
- Mesh network — каждая машина видит все остальные напрямую
- Стабильные IP (`100.x.x.x`) и MagicDNS
- Автоматические переподключения
- Безопасно (шифрование, ACL)
- Работает из любой сети

**Конфигурация:**

```bash
# Home server: узнать Tailscale IP
tailscale ip -4
# Например: 100.64.0.1

# Запускаем Orchestrator на Tailscale интерфейсе
./scripts/start-orchestrator.sh --host 100.64.0.1 --port 8000

# Или в systemd ExecStart:
# uvicorn ... --host 100.64.0.1 --port 8000
```

```yaml
# Gateway config
orchestrator:
  # Вариант 1: по IP
  api_url: "http://100.64.0.1:8000"
  
  # Вариант 2: по MagicDNS (если включено)
  api_url: "http://home-server:8000"
```

**Проверка:**
```bash
# На любой машине
tailscale status
# Должны видеть все машины

# Проверить доступность
curl http://100.64.0.1:8000/health
```

**Gateway на home server** может использовать `localhost:8000` или явно Tailscale IP для единообразия.

## Команды бота

### @BotFather setup
```
/setcommands
start - Главное меню
status - Статус системы
sessions - Активные сессии
usage - Расходы
budgets - Бюджеты
help - Помощь

/setdescription
Управление AI coding сессиями Herdr

/setabouttext
Herdr Telegram Gateway — удалённый контроль сессий, мониторинг расходов и бюджетов
```

### Список команд
- `/start` — главное меню
- `/status` — быстрый статус системы
- `/sessions` — список активных сессий
- `/usage [today|week|month]` — расходы за период
- `/budgets` — бюджеты и алерты
- `/help` — помощь и список команд

Все команды дублируются кнопками в меню для удобства.

## Реализация

### Phase 10 Tasks

#### 1. Setup & Infrastructure
- [ ] Создать структуру проекта `src/gateway/`
- [ ] Setup dependencies: `python-telegram-bot`, `fastapi`, `httpx`, `sqlalchemy`, `structlog`
- [ ] Config loader с support `{file:...}`
- [ ] Logging setup с secret redaction
- [ ] Database setup (SQLite для state)

#### 2. Orchestrator Client
- [ ] HTTP client к Orchestrator REST API
- [ ] Pydantic models для всех endpoints
- [ ] Retry logic с exponential backoff
- [ ] Error handling и mapping
- [ ] Unit tests (mock API responses)

#### 3. Telegram Bot Core
- [ ] Bot instance initialization
- [ ] Webhook endpoint (FastAPI)
- [ ] Command handlers: `/start`, `/status`, `/sessions`, `/usage`, `/budgets`, `/help`
- [ ] Callback query router
- [ ] Message handler для text input
- [ ] Error handler

#### 4. Menu System
- [ ] MenuBuilder — генерация InlineKeyboard
- [ ] Navigation tree — роутинг callback queries
- [ ] CardEditor — templates и edit_message_text
- [ ] Breadcrumb navigation
- [ ] Pagination для длинных списков
- [ ] Callback data encoding (короткие алиасы)

#### 5. State Machine
- [ ] FSM для многошаговых диалогов
- [ ] SQLite storage для state
- [ ] State transitions
- [ ] Timeout и cleanup
- [ ] Tests для всех flows

#### 6. Handlers Implementation
- [ ] System: главное меню, статус системы
- [ ] Machines: список, детали
- [ ] Sessions: список, детали, создание (multi-step), пауза/остановка
- [ ] Usage: расходы по периодам, по проектам, по моделям
- [ ] Budgets: список, детали, алерты
- [ ] Settings: уведомления, timezone, язык
- [ ] Permissions: approve/deny с validation

#### 7. Notifications
- [ ] NotificationSender
- [ ] Subscriptions management (DB)
- [ ] Notification types
- [ ] Throttling logic
- [ ] Callback buttons для уведомлений

#### 8. Event Polling
- [ ] Background task для polling events
- [ ] Cursor-based pagination
- [ ] Deduplication по event_id
- [ ] Reconnect handling
- [ ] Dispatch в NotificationSender

#### 9. Security
- [ ] Whitelist проверка user_id
- [ ] Secret redaction в выводе
- [ ] Rate limiting
- [ ] Request ID validation для approve/deny
- [ ] Audit logging всех команд

#### 10. Testing
- [ ] Unit tests (menu, formatters, security, validation)
- [ ] Integration tests (handlers, notifications, client)
- [ ] Contract tests (Orchestrator API)
- [ ] Manual testing (real Telegram bot)

#### 11. Deployment
- [ ] `setup-gateway.sh` script
- [ ] systemd service file
- [ ] `manage-gateway.sh` script
- [ ] Production config template
- [ ] VPN setup documentation
- [ ] nginx config для webhook

#### 12. Documentation
- [ ] User guide (как пользоваться ботом)
- [ ] Admin guide (настройка, деплой)
- [ ] API documentation (Orchestrator client)
- [ ] Troubleshooting

## Тестирование

### Unit Tests
- MenuBuilder: генерация InlineKeyboard, pagination, callback encoding
- Formatters: Orchestrator data → Telegram cards
- Security: secret redaction, whitelist, rate limiting
- Validation: input validation, request ID check
- StateMachine: transitions, timeout, cleanup

### Integration Tests
- Handlers: full flow (команда → state → API → ответ → карточка)
- Notifications: event → throttle → send → callback
- OrchestratorClient: mock API, retry, error mapping
- Multi-step input: создание сессии, отмена, timeout

### Contract Tests
- Orchestrator API: соответствие текущему API schema
- Telegram API: webhook payload, callback queries

### Manual Testing
- Все пути навигации в меню
- Все типы уведомлений
- Approve/deny flow
- Reconnect после сбоя
- Проверка на реальном Telegram боте

## Deployment

### Setup Script: `scripts/setup-gateway.sh`
```bash
#!/bin/bash
# 1. Проверить зависимости (Python 3.11+, pip, virtualenv)
# 2. Создать venv и установить dependencies
# 3. Создать config из template
# 4. Запросить bot token (или проверить существующий)
# 5. Setup database (SQLite)
# 6. Создать systemd service
# 7. Запустить и включить autostart
```

### Systemd Service: `src/gateway/gateway.service`
```ini
[Unit]
Description=Herdr Telegram Gateway
After=network.target

[Service]
Type=simple
User=herdr
Group=herdr
WorkingDirectory=/opt/herdr-gateway
Environment="PYTHONUNBUFFERED=1"
ExecStart=/opt/herdr-gateway/venv/bin/python -m gateway.main
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

### Management Script: `scripts/manage-gateway.sh`
```bash
#!/bin/bash
# Команды: install, uninstall, start, stop, restart, enable, disable, status, logs
# Аналогично manage-orchestrator-service.sh
```

## Webhook Setup через gateway.example.com

### Предварительная подготовка (выполняется вручную)

1. **DNS:**
   - Создать поддомен `gateway.example.com`
   - Прописать A-запись на IP home server
   - Дождаться propagation (обычно 5-15 минут)

2. **SSL Certificate:**
   - Получить Let's Encrypt сертификат для `gateway.example.com`
   - Использовать certbot или acme.sh
   - Автообновление через cron

```bash
# Пример с certbot
sudo certbot certonly --standalone -d gateway.example.com
# Сертификаты будут в:
# /etc/letsencrypt/live/gateway.example.com/fullchain.pem
# /etc/letsencrypt/live/gateway.example.com/privkey.pem
```

### Nginx Reverse Proxy

**Устанавливаем nginx на home server:**
```bash
sudo apt install nginx
```

**Конфигурация:** `/etc/nginx/sites-available/gateway.example.com`

```nginx
# Rate limiting zone для API и webhook
limit_req_zone $binary_remote_addr zone=telegram_webhook:10m rate=10r/s;
limit_req_zone $binary_remote_addr zone=api:10m rate=30r/m;

# Upstream для Gateway webhook
upstream telegram_gateway {
    server 127.0.0.1:8443;
}

# Upstream для Orchestrator API (future)
upstream orchestrator_api {
    server 100.64.0.1:8000;  # Tailscale IP
}

server {
    listen 80;
    server_name gateway.example.com;
    
    # Redirect HTTP → HTTPS
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name gateway.example.com;
    
    # SSL
    ssl_certificate /etc/letsencrypt/live/gateway.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/gateway.example.com/privkey.pem;
    
    # SSL настройки (современные)
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers 'ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384';
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;
    
    # Security headers
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    
    # Telegram Webhook
    location /telegram-webhook {
        # Rate limiting
        limit_req zone=telegram_webhook burst=20 nodelay;
        
        # Только Telegram IP ranges
        allow 149.154.160.0/20;
        allow 91.108.4.0/22;
        deny all;
        
        # Proxy к Gateway
        proxy_pass http://telegram_gateway;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        
        # Timeouts
        proxy_connect_timeout 10s;
        proxy_send_timeout 30s;
        proxy_read_timeout 30s;
        
        # Logging
        access_log /var/log/nginx/telegram-webhook.access.log;
        error_log /var/log/nginx/telegram-webhook.error.log;
    }
    
    # Orchestrator API (future, для Web UI)
    location /api/orchestrator/ {
        # Auth required (добавить позже: API key middleware)
        # limit_req zone=api burst=10 nodelay;
        
        # Закомментировано до Phase 11 (Web UI)
        # proxy_pass http://orchestrator_api/;
        # proxy_set_header Host $host;
        # proxy_set_header X-Real-IP $remote_addr;
        
        return 503 "API endpoint not yet available";
    }
    
    # Root (future Web UI)
    location / {
        # Закомментировано до Phase 11
        # root /var/www/herdr-webui;
        # try_files $uri $uri/ /index.html;
        
        return 200 "Herdr Gateway is running. Use Telegram bot.";
        add_header Content-Type text/plain;
    }
}
```

**Активация конфигурации:**
```bash
sudo ln -s /etc/nginx/sites-available/gateway.example.com /etc/nginx/sites-enabled/
sudo nginx -t  # Проверка конфигурации
sudo systemctl reload nginx
```

### Gateway Webhook Config

**Обновить `~/.config/herdr-gateway/config.yaml`:**

```yaml
telegram:
  bot_token: "{file:telegram-bot.token}"
  webhook:
    enabled: true
    url: "https://gateway.example.com/telegram-webhook"
    listen_host: "127.0.0.1"  # Слушаем только localhost, nginx проксирует
    listen_port: 8443
    cert_path: null  # SSL терминация на nginx
    key_path: null
  # ... остальное без изменений
```

### Gateway Application

**Webhook endpoint в FastAPI:**

```python
# src/gateway/main.py
from fastapi import FastAPI, Request, Response
from telegram import Update
from telegram.ext import Application

app = FastAPI()
bot_app: Application = None  # Инициализируется при старте

@app.post("/telegram-webhook")
async def telegram_webhook(request: Request):
    """Принимает webhook от Telegram через nginx"""
    try:
        data = await request.json()
        update = Update.de_json(data, bot_app.bot)
        await bot_app.process_update(update)
        return Response(status_code=200)
    except Exception as e:
        logger.error("webhook_error", error=str(e), exc_info=True)
        return Response(status_code=500)

@app.get("/health")
async def health():
    """Health check для мониторинга"""
    return {"status": "ok", "service": "herdr-gateway"}
```

### Setup Script Updates

**В `scripts/setup-gateway.sh` добавить:**

```bash
# Проверка nginx
if ! command -v nginx &> /dev/null; then
    echo "Installing nginx..."
    sudo apt install -y nginx
fi

# Проверка SSL сертификата
if [ ! -f /etc/letsencrypt/live/gateway.example.com/fullchain.pem ]; then
    echo "ERROR: SSL certificate not found for gateway.example.com"
    echo "Run: sudo certbot certonly --standalone -d gateway.example.com"
    exit 1
fi

# Установка nginx конфигурации
echo "Installing nginx config..."
sudo cp nginx/gateway.example.com.conf /etc/nginx/sites-available/gateway.example.com
sudo ln -sf /etc/nginx/sites-available/gateway.example.com /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

# Регистрация webhook в Telegram
echo "Setting webhook..."
WEBHOOK_URL="https://gateway.example.com/telegram-webhook"
BOT_TOKEN=$(cat ~/.config/herdr-gateway/telegram-bot.token)
curl -X POST "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
     -d "url=${WEBHOOK_URL}" \
     -d "max_connections=100" \
     -d "drop_pending_updates=true"

# Проверка webhook
curl -X GET "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo"
```

### Telegram Webhook Registration

**Регистрация webhook (выполняется автоматически setup script):**

```bash
BOT_TOKEN=$(cat "$HOME/.config/herdr-gateway/telegram-bot.token")
WEBHOOK_URL="https://gateway.example.com/telegram-webhook"

# Установить webhook
curl -X POST "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
     -H "Content-Type: application/json" \
     -d "{
         \"url\": \"${WEBHOOK_URL}\",
         \"max_connections\": 100,
         \"drop_pending_updates\": true
     }"

# Проверить webhook
curl "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo"
```

**Ожидаемый ответ:**
```json
{
  "ok": true,
  "result": {
    "url": "https://gateway.example.com/telegram-webhook",
    "has_custom_certificate": false,
    "pending_update_count": 0,
    "max_connections": 100
  }
}
```

### Мониторинг и отладка

**Проверка работы:**
```bash
# Логи nginx
sudo tail -f /var/log/nginx/telegram-webhook.access.log
sudo tail -f /var/log/nginx/telegram-webhook.error.log

# Логи Gateway
sudo journalctl -u herdr-gateway -f

# Статус webhook в Telegram
curl "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo"

# Тест webhook вручную (из Telegram IP)
curl -X POST https://gateway.example.com/telegram-webhook \
     -H "Content-Type: application/json" \
     -d '{"update_id": 1, "message": {"text": "test"}}'
```

**Troubleshooting:**

1. **Webhook не срабатывает:**
   - Проверить DNS: `dig gateway.example.com` → должен вернуть IP home server
   - Проверить SSL: `curl -v https://gateway.example.com/telegram-webhook`
   - Проверить Telegram IP whitelist в nginx
   - Проверить что Gateway слушает на `127.0.0.1:8443`

2. **502 Bad Gateway:**
   - Gateway не запущен: `sudo systemctl status herdr-gateway`
   - Неправильный порт в nginx upstream: проверить `127.0.0.1:8443`

3. **429 Too Many Requests:**
   - Rate limit сработал: увеличить в nginx `rate=` или `burst=`

4. **SSL ошибки:**
   - Сертификат истёк: `sudo certbot renew`
   - Неправильные пути в nginx: проверить `/etc/letsencrypt/live/gateway.example.com/`

### Структура файлов

```
/etc/nginx/
  sites-available/
    gateway.example.com           # Конфигурация nginx
  sites-enabled/
    gateway.example.com -> ../sites-available/gateway.example.com

/etc/letsencrypt/live/gateway.example.com/
  fullchain.pem             # SSL сертификат
  privkey.pem               # Приватный ключ

/var/log/nginx/
  telegram-webhook.access.log
  telegram-webhook.error.log

~/.config/herdr-gateway/
  config.yaml               # Gateway конфигурация
  telegram-bot.token        # Bot token (600 permissions)
```

### Security Checklist

- [x] SSL терминация на nginx (не в Gateway)
- [x] Только Telegram IP ranges в nginx allow list
- [x] Rate limiting на webhook endpoint
- [x] Gateway слушает только на localhost
- [x] Bot token в отдельном файле с 600 permissions
- [x] Security headers в nginx (HSTS, X-Frame-Options)
- [x] Логи не содержат токены и секреты
- [x] Webhook URL использует HTTPS
- [x] Certbot autorenew настроен

### Future: Web UI (Phase 11)

Когда будем делать Web UI, раскомментируем в nginx:
- `location /api/orchestrator/` — REST API для frontend
- `location /` — SPA (React/Vue)

Структура будет:
- `https://gateway.example.com/` — Web UI
- `https://gateway.example.com/api/orchestrator/` — REST API
- `https://gateway.example.com/telegram-webhook` — Telegram webhook (как сейчас)

## Acceptance Criteria

- [ ] Можно открыть главное меню через `/start`
- [ ] Навигация по всем разделам работает (одна редактируемая карточка)
- [ ] Можно создать новую сессию через многошаговый ввод
- [ ] Можно поставить сессию на паузу / возобновить / остановить
- [ ] Расходы отображаются с визуализацией (ASCII charts)
- [ ] Бюджеты и алерты показываются корректно
- [ ] Уведомления приходят (budget alert, quota exhausted, session waiting)
- [ ] Approve/deny запросов работает с request ID validation
- [ ] Секреты не попадают в Telegram (API keys, tokens, env vars)
- [ ] Rate limiting защищает от спама
- [ ] Event polling работает с cursor и deduplication
- [ ] Reconnect восстанавливает пропущенные события
- [ ] Gateway использует только Orchestrator API (не пишет в БД)
- [ ] Systemd service запускается и автостартует
- [ ] Webhook работает на `https://gateway.example.com/telegram-webhook`
- [ ] VPN доступ к Orchestrator API работает с всех машин

## Future Enhancements (post-Phase 10)

- Inline mode для быстрых команд из любого чата
- Web UI на `https://gateway.example.com` (React SPA)
- Графики через matplotlib (PNG images) вместо ASCII
- Голосовые сообщения для отчётов (text-to-speech)
- Multi-user support с ролями (admin, viewer)
- Интеграция с другими мессенджерами (Slack, Discord)
- Mobile app (React Native) с теми же capabilities

## Notes

- Token хранится только в `~/.config/herdr-gateway/telegram-bot.token` (mode 600), в репозиторий не коммитится
- User ID `1000000001` — Costa (whitelist)
- Webhook domain `gateway.example.com` — настроить DNS и Let's Encrypt
- VPN — рекомендуется для Orchestrator API access (безопаснее публичного endpoint)
- Все команды дублируются кнопками — команды для power users, меню для всех
- Карточки редактируются (`edit_message_text`), не создаются заново
- Пользовательские текстовые сообщения удаляются после обработки
- Callback data ограничена 64 байтами — использовать короткие алиасы
- Event polling каждые 10 секунд — balance между latency и load
- Throttling уведомлений: не спамить одинаковыми алертами чаще 5 минут
