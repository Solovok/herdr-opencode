# Production Deployment

Инструкции по развёртыванию оркестратора в production режиме.

## Systemd Service (Рекомендуется)

### Преимущества

- ✅ Автоматический запуск при загрузке системы
- ✅ Автоматический перезапуск при сбоях
- ✅ Работает в фоне (не требует открытого терминала)
- ✅ Интеграция с journald для логов
- ✅ Security hardening
- ✅ User-mode (не требует root прав)

### Быстрый старт

**1. Убедитесь что оркестратор работает в development режиме:**

```bash
# Если ещё не установлен — выполните базовую установку
./scripts/setup-db.sh
cd src/orchestrator && cp .env.example .env && nano .env
cd ../..

# Запустите для проверки
./scripts/start-orchestrator.sh
# Ctrl+C чтобы остановить
```

**2. Установите systemd service:**

```bash
./scripts/manage-orchestrator-service.sh install
```

Скрипт проверит:
- Наличие `.env` файла
- Наличие virtual environment
- Создаст user systemd service

**3. Запустите service:**

```bash
./scripts/manage-orchestrator-service.sh start
```

**4. Проверьте что работает:**

```bash
./scripts/manage-orchestrator-service.sh status
curl http://localhost:8000/api/v1/health
```

Ожидаемый результат:
```
● orchestrator.service - Herdr OpenCode Orchestrator
     Loaded: loaded
     Active: active (running) since ...
```

**5. Включите autostart:**

```bash
./scripts/manage-orchestrator-service.sh enable
```

Теперь оркестратор будет автоматически запускаться после перезагрузки системы.

### Управление service

```bash
# Статус
./scripts/manage-orchestrator-service.sh status

# Логи (live tail, Ctrl+C для выхода)
./scripts/manage-orchestrator-service.sh logs

# Перезапустить (например после изменения .env)
./scripts/manage-orchestrator-service.sh restart

# Остановить
./scripts/manage-orchestrator-service.sh stop

# Запустить заново
./scripts/manage-orchestrator-service.sh start

# Отключить autostart
./scripts/manage-orchestrator-service.sh disable

# Удалить service
./scripts/manage-orchestrator-service.sh uninstall
```

### Логи

**Просмотр логов через journalctl:**

```bash
# Live tail
journalctl --user -u orchestrator.service -f

# Последние 100 строк
journalctl --user -u orchestrator.service -n 100

# За последний час
journalctl --user -u orchestrator.service --since "1 hour ago"

# С определённого времени
journalctl --user -u orchestrator.service --since "2026-10-22 10:00:00"

# Grep по ошибкам
journalctl --user -u orchestrator.service | grep -i error
```

**Или через скрипт:**

```bash
./scripts/manage-orchestrator-service.sh logs
```

### Обновление конфигурации

После изменения `.env` или кода:

```bash
# Перезапустить service
./scripts/manage-orchestrator-service.sh restart
```

После изменения `orchestrator.service` файла:

```bash
# Переустановить service
./scripts/manage-orchestrator-service.sh uninstall
./scripts/manage-orchestrator-service.sh install
./scripts/manage-orchestrator-service.sh start
```

### Миграции базы данных

Если добавились новые миграции:

```bash
# Остановить service
./scripts/manage-orchestrator-service.sh stop

# Применить миграции
cd src/orchestrator
source venv/bin/activate
alembic upgrade head

# Запустить service
cd ../..
./scripts/manage-orchestrator-service.sh start
```

### Проверка после перезагрузки

```bash
# Перезагрузить систему
sudo reboot

# После загрузки — проверить что service запустился
./scripts/manage-orchestrator-service.sh status
curl http://localhost:8000/api/v1/health
```

Ожидаемый результат — service активен, health check возвращает "ok".

## Мониторинг

### Health Check

```bash
# Простая проверка
curl -f http://localhost:8000/api/v1/health || echo "Orchestrator не отвечает"

# С парсингом ответа
curl -s http://localhost:8000/api/v1/health | jq '.status'
```

### Автоматический мониторинг

Создайте cron job для периодической проверки:

```bash
# Добавить в crontab
crontab -e

# Проверка каждые 5 минут
*/5 * * * * curl -sf http://localhost:8000/api/v1/health > /dev/null || systemctl --user restart orchestrator.service
```

### Prometheus (будущее)

В следующих фазах будет добавлен Prometheus endpoint для метрик:
- Количество активных сессий
- Latency API запросов
- Database connection pool
- Usage statistics

## Безопасность

### Настройки systemd service

Текущие security settings:

```ini
NoNewPrivileges=true       # Запрет эскалации привилегий
PrivateTmp=true           # Изолированный /tmp
ProtectSystem=strict      # Read-only system directories
ProtectHome=read-only     # Read-only home (кроме рабочей директории)
```

### Рекомендации

1. **Ограничьте доступ к .env файлу:**
   ```bash
   chmod 600 src/orchestrator/.env
   ```

2. **Используйте firewall для ограничения доступа к порту:**
   ```bash
   # Разрешить только локальные подключения
   sudo ufw allow from 127.0.0.1 to any port 8000
   ```

3. **Регулярно обновляйте зависимости:**
   ```bash
   cd src/orchestrator
   source venv/bin/activate
   pip list --outdated
   ```

## Troubleshooting

### Service не запускается

```bash
# Проверить логи
./scripts/manage-orchestrator-service.sh logs

# Или
journalctl --user -u orchestrator.service -n 50

# Проверить что .env существует
ls -la src/orchestrator/.env

# Проверить что venv существует
ls -la src/orchestrator/venv/

# Попробовать запустить вручную
cd src/orchestrator
source venv/bin/activate
python -m app.main
```

### Service запускается но падает

```bash
# Проверить логи на ошибки
journalctl --user -u orchestrator.service | grep -i error

# Проверить подключение к БД
psql "$DATABASE_URL" -c "SELECT 1"

# Проверить порт
lsof -i :8000
```

### После перезагрузки service не запустился

```bash
# Проверить что lingering включен
loginctl show-user $USER | grep Linger

# Включить lingering
loginctl enable-linger $USER

# Проверить что service enabled
systemctl --user list-unit-files | grep orchestrator

# Включить autostart
./scripts/manage-orchestrator-service.sh enable
```

## Альтернативные варианты

### Supervisor

Если systemd недоступен, можно использовать supervisor:

```bash
sudo apt-get install supervisor

# Создать конфиг
sudo nano /etc/supervisor/conf.d/orchestrator.conf
```

```ini
[program:orchestrator]
command=/opt/herdr-opencode/src/orchestrator/venv/bin/python -m app.main
directory=/opt/herdr-opencode/src/orchestrator
user=costa
autostart=true
autorestart=true
stderr_logfile=/var/log/orchestrator.err.log
stdout_logfile=/var/log/orchestrator.out.log
environment=PATH="/opt/herdr-opencode/src/orchestrator/venv/bin"
```

```bash
sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl status orchestrator
```

### Docker (будущее)

Dockerfile будет добавлен в следующих фазах для упрощённого deployment.

## Бэкапы

### База данных

```bash
# Создать backup
pg_dump "$DATABASE_URL" > backup_$(date +%Y%m%d_%H%M%S).sql

# Восстановить из backup
psql "$DATABASE_URL" < backup_20261022_120000.sql
```

### Автоматические бэкапы

```bash
# Добавить в crontab
crontab -e

# Бэкап каждую ночь в 2:00
0 2 * * * pg_dump "postgresql://herdr:herdr_password@localhost:5432/herdr_orchestrator" > /backups/orchestrator_$(date +\%Y\%m\%d).sql

# Удаление старых бэкапов (старше 7 дней)
0 3 * * * find /backups -name "orchestrator_*.sql" -mtime +7 -delete
```

## Production Checklist

- [ ] База данных создана и миграции применены
- [ ] `.env` файл настроен с production значениями
- [ ] `SECRET_KEY` сгенерирован случайным образом (32+ символов)
- [ ] Systemd service установлен и запущен
- [ ] Autostart включен (`enable`)
- [ ] Health check возвращает "ok"
- [ ] Логи проверены на ошибки
- [ ] После перезагрузки service запускается автоматически
- [ ] Настроены бэкапы базы данных
- [ ] Настроен мониторинг (cron health check или внешний мониторинг)
- [ ] Файл `.env` имеет права 600
- [ ] Firewall настроен (если нужен внешний доступ)
