# Environment Configuration Guide

Руководство по настройке переменных окружения для herdr-opencode.

## Оглавление

- [Orchestrator (Phase 5)](#orchestrator-phase-5)
- [Provider Registry (Phase 6)](#provider-registry-phase-6) — *планируется*
- [Runtime Adapters (Phase 9)](#runtime-adapters-phase-9) — *планируется*
- [Telegram Gateway (Phase 10)](#telegram-gateway-phase-10) — *планируется*

---

## Orchestrator (Phase 5)

**Рабочая директория:** `src/orchestrator/`  
**Файл конфигурации:** `src/orchestrator/.env`

### Базовая настройка

Скопируйте example файл:
```bash
cd src/orchestrator
cp .env.example .env
# Отредактируйте .env согласно инструкциям ниже
```

**⚠️ Важно:** Файл `.env` должен находиться в `src/orchestrator/`, не в корне проекта.

### Обязательные переменные

#### DATABASE_URL
**Формат:** `postgresql://USER:PASSWORD@HOST:PORT/DATABASE`

**Описание:** Connection string для PostgreSQL базы данных.

**Пример:**
```bash
DATABASE_URL=postgresql://herdr:herdr_password@localhost:5432/herdr_orchestrator
```

**Как получить:**
1. Установите PostgreSQL (если еще не установлен):
   ```bash
   sudo apt-get install postgresql postgresql-contrib  # Ubuntu/Debian
   # или
   brew install postgresql  # macOS
   ```

2. Запустите setup script:
   ```bash
   ./scripts/setup-db.sh
   ```
   
   Это создаст:
   - User: `herdr`
   - Password: `herdr_password`
   - Database: `herdr_orchestrator`

3. Скопируйте connection string из вывода скрипта в `.env`

**Production:**
- Используйте сильный пароль
- Рассмотрите использование managed PostgreSQL (AWS RDS, DigitalOcean, etc.)
- Настройте SSL: `?sslmode=require` в конце URL

#### SECRET_KEY
**Формат:** Случайная строка 32+ символов

**Описание:** Секретный ключ для подписи токенов и session data. В будущем будет использоваться для JWT tokens и CSRF protection.

**Как сгенерировать:**
```bash
# Вариант 1: OpenSSL
openssl rand -hex 32

# Вариант 2: Python
python3 -c "import secrets; print(secrets.token_hex(32))"

# Вариант 3: /dev/urandom
head -c 32 /dev/urandom | base64
```

**Пример:**
```bash
SECRET_KEY=a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2w3x4y5z6
```

**⚠️ Важно:**
- Никогда не коммитьте SECRET_KEY в git
- Используйте уникальный ключ для каждого окружения (dev, staging, production)
- Ротируйте ключ при подозрении на компрометацию

### Опциональные переменные

#### HOST
**По умолчанию:** `0.0.0.0`

**Описание:** IP адрес для привязки сервера.

**Варианты:**
- `0.0.0.0` — слушать на всех интерфейсах (доступно извне)
- `127.0.0.1` — только локальные подключения
- `192.168.x.x` — конкретный интерфейс

**Пример:**
```bash
HOST=127.0.0.1  # Только localhost
```

#### PORT
**По умолчанию:** `8000`

**Описание:** TCP порт для HTTP сервера.

**Пример:**
```bash
PORT=8080
```

**Примечание:** Порты < 1024 требуют root привилегий на Linux.

#### LOG_LEVEL
**По умолчанию:** `INFO`

**Описание:** Уровень логирования.

**Допустимые значения:**
- `DEBUG` — максимальная детализация (для разработки)
- `INFO` — информаци��нные сообщения (рекомендуется для production)
- `WARNING` — только предупреждения и ошибки
- `ERROR` — только ошибки

**Пример:**
```bash
LOG_LEVEL=DEBUG  # Для разработки
```

### Полный пример .env

**Файл:** `src/orchestrator/.env`

```bash
# Database
DATABASE_URL=postgresql://herdr:herdr_password@localhost:5432/herdr_orchestrator

# Server
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO

# Security
SECRET_KEY=a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2w3x4y5z6
```

**Примечание:** Все переменные кроме DATABASE_URL и SECRET_KEY имеют разумные defaults и могут быть опущены.

### Проверка конфигурации

После настройки проверьте что все работает:

```bash
cd src/orchestrator
source venv/bin/activate

# Проверить подключение к БД
alembic upgrade head

# Запустить сервер
python -m app.main
```

Откройте http://localhost:8000/api/v1/health — должны увидеть:
```json
{
  "status": "ok",
  "database": "connected",
  "timestamp": "2026-10-22T..."
}
```

---

## Provider Registry (Phase 6)

> **Статус:** Планируется  
> **Файл:** `src/orchestrator/.env` (дополнения к существующему)

Эта секция будет обновлена при реализации Phase 6.

### Планируемые переменные

#### KEYRING_BACKEND
Бэкенд для хранения секретов (credentials для providers).

**Варианты:**
- `system` — OS keyring (macOS Keychain, Windows Credential Manager, Linux Secret Service)
- `file` — зашифрованный файл (для dev/testing)
- `vault` — HashiCorp Vault (для production)

#### ANTHROPIC_API_KEY
API ключ для Anthropic (для тестирования доступности provider).

**Как получить:**
1. Зарегистрируйтесь на https://console.anthropic.com
2. Создайте API key в Settings → API Keys
3. Скопируйте ключ (показывается только один раз)

**Пример:**
```bash
ANTHROPIC_API_KEY=sk-ant-api03-...
```

---

## Runtime Adapters (Phase 9)

> **Статус:** Планируется  
> **Файл:** `src/orchestrator/.env` (дополнения)

### Планируемые переменные

#### OPENCODE_CLI_PATH
Путь к opencode CLI для запуска runtime sessions.

**По умолчанию:** `opencode` (из PATH)

**Пример:**
```bash
OPENCODE_CLI_PATH=/usr/local/bin/opencode
```

#### CLAUDE_CLI_PATH
Fallback путь к Claude Code CLI.

**По умолчанию:** `claude` (из PATH)

**Пример:**
```bash
CLAUDE_CLI_PATH=/usr/local/bin/claude
```

#### RUNTIME_WORKSPACE_DIR
Базовая директория для workspace'ов runtime sessions.

**По умолчанию:** `~/.herdr/workspaces`

**Пример:**
```bash
RUNTIME_WORKSPACE_DIR=/var/lib/herdr/workspaces
```

---

## Telegram Gateway (Phase 10)

> **Статус:** Планируется  
> **Файл:** `src/orchestrator/.env` (дополнения)

### Планируемые переменные

#### TELEGRAM_BOT_TOKEN
Token для Telegram bot.

**Как получить:**
1. Напишите [@BotFather](https://t.me/botfather) в Telegram
2. Отправьте `/newbot`
3. Следуйте инструкциям
4. Скопируйте токен

**Пример:**
```bash
TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
```

#### TELEGRAM_ALLOWED_USERS
Comma-separated список Telegram user IDs с доступом к боту.

**Как узнать свой user ID:**
1. Напишите [@userinfobot](https://t.me/userinfobot)
2. Отправьте любое сообщение
3. ��копируйте "Id"

**Пример:**
```bash
TELEGRAM_ALLOWED_USERS=123456789,987654321
```

#### TELEGRAM_WEBHOOK_URL
URL для webhook (если не используете polling).

**Пример:**
```bash
TELEGRAM_WEBHOOK_URL=https://api.example.com/telegram/webhook
```

---

## Безопасность

### Общие правила

1. **Никогда не коммитьте .env файлы**
   - `.env` должен быть в `.gitignore`
   - Используйте `.env.example` как template без реальных значений

2. **Разделяйте окружения**
   - `.env.development` — для локальной разработки
   - `.env.staging` — для staging сервера
   - `.env.production` — для production (храните в secrets manager)

3. **Используйте secrets managers в production**
   - AWS Secrets Manager
   - HashiCorp Vault
   - Azure Key Vault
   - Google Secret Manager

4. **Ограничивайте права доступа**
   ```bash
   chmod 600 .env  # Только владелец может читать/писать
   ```

5. **Ротируйте секреты**
   - SECRET_KEY — при подозрении на компрометацию
   - API keys — регулярно (раз в 90 дней)
   - Database passwords — раз в год или при уходе сотрудника

### Проверка безопасности

```bash
# Убедитесь что .env в gitignore
grep -q "^\.env$" .gitignore && echo "✅ .env ignored" || echo "⚠️  Add .env to .gitignore"

# Проверьте права доступа
ls -la src/orchestrator/.env

# Убедитесь что нет .env в истории git
git log --all --full-history -- "*/.env"
```

### Что делать если .env попал в git

1. **Немедленно ротируйте все секреты:**
   ```bash
   # Новый SECRET_KEY
   openssl rand -hex 32
   
   # Смените database password
   sudo -u postgres psql
   ALTER USER herdr WITH PASSWORD 'new_password';
   
   # Ревокните API keys в консолях провайдеров
   ```

2. **Удалите из истории:**
   ```bash
   # С помощью git-filter-repo (рекомендуется)
   git filter-repo --path src/orchestrator/.env --invert-paths
   
   # Или BFG Repo-Cleaner
   bfg --delete-files .env
   ```

3. **Force push (осторожно!):**
   ```bash
   git push --force --all
   git push --force --tags
   ```

4. **Уведомите команду** о необходимости обновить локальные копии

---

## Troubleshooting

### Database connection failed

**Ошибка:**
```
sqlalchemy.exc.OperationalError: could not connect to server
```

**Решения:**
1. Проверьте что PostgreSQL запущен:
   ```bash
   sudo systemctl status postgresql  # Linux
   brew services list  # macOS
   ```

2. Проверьте credentials:
   ```bash
   psql $DATABASE_URL
   ```

3. Проверьте что database существует:
   ```bash
   psql -U herdr -l
   ```

4. Создайте database если нет:
   ```bash
   ./scripts/setup-db.sh
   ```

### Invalid SECRET_KEY

**Ошибка:**
```
ValueError: SECRET_KEY must be at least 32 characters
```

**Решение:**
Сгенерируйте новый ключ:
```bash
openssl rand -hex 32
```

### Permission denied

**Ошибка:**
```
PermissionError: [Errno 13] Permission denied: '.env'
```

**Решение:**
```bash
chmod 600 src/orchestrator/.env
```

### Missing .env file

**Ошибка:**
```
pydantic_core._pydantic_core.ValidationError: Field required
```

**Решение:**
Создайте `.env` из example:
```bash
cd src/orchestrator
cp .env.example .env
# Отредактируйте значения
nano .env
```

---

## Шаблоны для разных окружений

### Development

```bash
# .env.development
DATABASE_URL=postgresql://herdr:dev_password@localhost:5432/herdr_dev
SECRET_KEY=dev-secret-key-not-for-production-32chars
HOST=127.0.0.1
PORT=8000
LOG_LEVEL=DEBUG
```

### Staging

```bash
# .env.staging
DATABASE_URL=postgresql://herdr:staging_password@db.staging.example.com:5432/herdr_staging
SECRET_KEY=staging-secret-from-secrets-manager
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO
```

### Production

```bash
# .env.production
DATABASE_URL=postgresql://herdr:${DB_PASSWORD}@db.prod.example.com:5432/herdr_prod?sslmode=require
SECRET_KEY=${SECRET_KEY_FROM_VAULT}
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO
```

**Примечание:** В production используйте переменные из secrets manager, не храните значения в файле.

---

## История изменений

| Фаза | Дата | Изменения |
|------|------|-----------|
| Phase 5 | 2026-10-22 | Начальная версия: DATABASE_URL, SECRET_KEY, HOST, PORT, LOG_LEVEL |
| Phase 6 | TBD | Добавлены: KEYRING_BACKEND, ANTHROPIC_API_KEY |
| Phase 9 | TBD | Добавлены: OPENCODE_CLI_PATH, CLAUDE_CLI_PATH, RUNTIME_WORKSPACE_DIR |
| Phase 10 | TBD | Добавлены: TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USERS, TELEGRAM_WEBHOOK_URL |

---

## Дополнительные ресурсы

- [Orchestrator README](../src/orchestrator/README.md)
- [Phase 5 Implementation](work/phase_5/implementation.md)
- [Twelve-Factor App: Config](https://12factor.net/config)
- [OWASP: Secrets Management](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html)

---

**Последнее обновление:** Phase 5 (2026-10-22)  
**Следующее обновление:** Phase 6 — Provider Registry
