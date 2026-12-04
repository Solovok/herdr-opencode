# Herdr Telegram Gateway

Удалённое управление AI coding сессиями через Telegram.

**Статус:** Phase 10 завершена; Telegram переведён на forum-темы (2026-10-28),
добавлены rich messages и live streaming ответов (2026-11-16),
развёрнут на `gateway-host`.

> В домашней сети провайдер блокирует `api.telegram.org`. Сейчас gateway
> работает в **polling** через локальный Xray HTTP-прокси
> `http://127.0.0.1:3128`. Webhook-транспорт и ingress `gateway.example.com` →
> Tailscale → gateway-host подготовлены, но временно отключены: Telegram
> периодически не может достучаться до VDS. Оркестратор вызывается напрямую
> по Tailscale, прокси на него не распространяется.

## Что умеет

**Forum-темы**
- General — системные сообщения и общее управление.
- Одна тема = одна logical session; обычный текст в теме уходит в модель.
- Переименование темы не ломает привязку.
- Pinned-панель: pause/resume/stop/complete/sync/transfer/info/archive.
- При закрытии pane тема получает уведомление с кнопками «Открыть» и «В архив».
- Archive снимает полный snapshot сессии (safe point + чистый git), отвязывает
  её от машины и закрывает pane/тему; restore из истории импортирует snapshot
  на выбранную машину и создаёт новую тему.
- Если целевая машина выключена, transfer предлагает «Архивировать»,
  «Перенести, когда включится» или «Отмена». Отложенный перенос сохраняет
  snapshot и восстанавливает сессию автоматически, когда машина станет
  доступна (`history.auto_restore`, по умолчанию включено). Если auto
  выключен, сессия ждёт ручного восстановления из истории.
- Existing OpenCode panes импортируются в сессии и темы.
- Pane без OpenCode-сессии в Telegram не дублируется.
- Даже если pane/TUI уже открыты, тема появится только после создания
  OpenCode-сессии — то есть после первого отправленного сообщения в pane.
- Тема следует за реальной сессией в pane: `ctrl+p → Switch session`
  обнаруживается по заголовку `OC | <title>` и перепривязывает тему.
- General полностью изолирован: в теме не появляются General-команды, меню
  и General-callback-кнопки.
- Команды темы: `/status`, `/pause`, `/resume`, `/stop`, `/complete`, `/sync`,
  `/send`, `/transfer`, `/rename`, `/archive`, `/open`, `/bind`, `/cancel`, `/help`.
- Статус отправки: `✅ Принято!`, затем `⏳ Работаю ...`; удаляется после
  ответа, формы или запроса прав. Для сообщений из pane статус не создаётся.

**Мониторинг**
- `/status`, `/machines`, `/sessions`, `/projects`, `/history`, `/usage [today|week|month]`, `/budgets`
- `/show <session>` — последние сообщения, ожидающие разрешения и вопросы

**Управление**
- `/new` — мастер создания сессии (проект → машина → провайдер → модель → задача)
- `/send <session> <текст>` — сообщение агенту
- `/pause`, `/stop`, `/complete`, `/sync`
- `/transfer <session> <machine>` — export/import рантайма + передача lease (idempotent)
- `/approve <permission_id> [always]`, `/deny <permission_id>`
- `/answer <session> <form_id> <текст|JSON>`
- `/import` — импорт существующих OpenCode panes
- `/newproject` — мастер создания проекта (ID, имя, рабочая папка, Git URL)
- `/setfolder <project> <abs_path>` — изменить рабочую папку проекта
- `/send` или кнопка «Ответить» — продолжить диалог в сессии
- голосовое сообщение в теме распознаётся faster-whisper и уходит в сессию
- `/newbudget` — мастер создания бюджета (global/project/session/account/provider/model)
- Каталог моделей: провайдер → модель, пагинация, context/output limits
- `/cancel` — отмена диалога
- Настройки: подписки, часовой пояс (язык — RU, EN в Phase 12)

**Уведомления**
- permission requests с inline Approve/Deny
- вопросы агента (forms) с inline-кнопками вариантов, полными описаниями и
  свободным ответом (`custom: true` или строковое поле без options);
  multi-field форма — отдельный пост на вопрос, ответы уходят одним `reply_form`
- сообщения permission/form схлопываются в компактный статус, когда запрос
  обработан в Telegram **или в терминале**; gateway хранит message id в
  `interactive_messages` и реагирует на `session.permission_resolved` /
  `session.form_resolved`
- budget soft/hard, quota exhausted
- session failed/transferred/completed

**Голос с часов (voice ingress)**
- `POST /audio` принимает raw WAV от часов: `Authorization: Bearer <token>`,
  `Idempotency-Key: <uuid>`, тело — PCM mono 16 kHz 16 bit, до 2 МБ.
- Файл сохраняется в `voice/`, ответ 200 отдаётся сразу; распознавание и
  отправка в сессию идут в фоне (после рестарта незавершённые повторяются).
- Транскрипт уходит в `voice_ingress.session_id` как обычное сообщение
  (`request_id=voice:<uuid>`), агент отвечает в сессию.
- Транскрипт дополнительно публикуется в Telegram-тему сессии, чтобы чат
  читался как обычная переписка; сбой публикации не влияет на доставку.
- `GET /audio/targets` — список адресатов для выбора на часах (labels only),
  `default`; выбор передаётся в `POST /audio?target=<id>` (или `X-Voice-Target`).
- `reply_text` в `GET /audio/{uuid}` заполняется первым ответом агента; часы
  опрашивают статус и показывают полный текст.
- Включается секцией `voice_ingress` в конфиге; токен — отдельный для часов.

**Файлы**
- документ или фото, отправленные в тему, скачиваются из Telegram и уходят в
  оркестратор; он кладёт файл в инбокс сессии, а в промпт добавляется
  абсолютный путь — агент читает файл своими инструментами
- подпись сохраняется как текст запроса: если в ней указано, куда положить
  файл, агент переносит его туда
- агент отправляет файл инструментом `send_document(path, caption)` из
  плагина `herdr-files`; оркестратор проверяет путь (внутри рабочей папки,
  symlink-safe, allowlist расширений, ≤ 50 МБ) и отдаёт gateway по одноразовому
  токену, а gateway присылает документ в тему сессии
- входящие ограничены 20 МБ (лимит Bot API на `getFile`)
- работают сессии на любой машине: для удалённой машины входящий файл
  уходит в её helper (`/fs/inbox-write`), а исходящий плагин читает локально
  и загружает байты в оркестратор

## Стриминг и rich-сообщения

Ответ ассистента больше не ждёт только финального события `session.message_added`:

```
OpenCode SSE /api/event
        ↓
Orchestrator StreamHub (один upstream на машину)
        ↓  SSE /sessions/{id}/stream
Gateway StreamManager (streaming.py)
        ↓
Telegram: rich message / private draft
```

### Как это работает

- `StreamHub` в оркестраторе читает SSE OpenCode, нормализует
  `session.text.started/delta/ended`, `session.tool.*` и
  `session.execution.succeeded/failed` и раздаёт их по runtime session id.
- Gateway `StreamManager` держит одну SSE-подписку на активную тему или
  chat-mode сессию.
- В форум-теме создаётся одно сообщение, которое обновляется через
  `editMessageText` с `rich_message` не чаще `streaming.edit_interval_seconds`.
- В private chat используется `sendRichMessageDraft`; финал отправляется
  `sendRichMessage` и сохраняется в чате.
- Tool-события показываются строкой `🔧 <tool>…`, затем `✅ <tool>` или
  `⚠️ <tool>`. Когда начинается текст ответа, статус заменяется ответом.
- Финальный rich-ответ содержит только текст ответа: заголовки, списки,
  таблицы, code-блоки и ссылки.
- Если стрим недоступен, опоздал или упал, обычный event poller отправляет
  финальный rich-ответ; дубль подавляется по `runtime_message_id`.
- Если сообщение стрима живёт дольше `streaming.final_notice_seconds`
  (по умолчанию 120 с), после ответа в тему приходит
  `✅ Готово · смотреть ответ` со ссылкой на сообщение с ответом: правки не
  поднимают тему, и в длинном ходе ответ иначе теряется над уведомлениями.
- Восстановленная из снапшота сессия возвращает тему: `session.restored`
  переоткрывает архивную тему или создаёт новую. Подавленные
  (`pane_switched`) сессии тему не получают.

### Настройки

```yaml
streaming:
  enabled: true
  edit_interval_seconds: 1.5   # частота правок в теме
  active_refresh_seconds: 2.0  # как часто искать новые темы/chat-mode
  reconnect_seconds: 3.0       # базовый backoff SSE
  delivery_wait_seconds: 3.0   # сколько poller ждёт стрим перед fallback
  final_notice_seconds: 120.0  # «✅ Готово» со ссылкой; 0 — выключить
```

`enabled: false` полностью отключает стриминг и оставляет только финальную
отправку через poller.

### Файлы

- `src/gateway/rich.py` — rich-сообщения, разбиение по блокам, code-fences,
  таблицы, лимиты, sanitize HTML, fallback MarkdownV2/plain.
- `src/gateway/streaming.py` — SSE-подписки, throttled edits, drafts,
  tool-статусы, dedupe по `runtime_message_id`.
- `src/orchestrator/app/services/stream_hub.py` — fan-out событий OpenCode.
- `src/orchestrator/app/api/routes.py` — `GET /sessions/{id}/stream`.

### Диагностика

- `stream_manager_started` — стриминг запущен.
- `stream_session_failed` — SSE к оркестратору оборвался; gateway
  переподключится, а poller отправит финал, если стрим не успел.
- `stream_initial_failed` / `stream_edit_failed` / `stream_draft_failed` —
  Telegram не принял сообщение; частичное сообщение удаляется, финал идёт
  через poller.
- `stream_final_edit_failed` — финальный rich-edit не удался; poller
  отправит ответ заново.

### Ограничения

- `delivered`-маркеры живут в памяти gateway; при рестарте в редком окне
  между стрим-финалом и обработкой события возможен повтор финала.
- Private chat подхватывается supervisor-циклом (до
  `active_refresh_seconds`), а не мгновенно при входе в chat mode.
- При fallback MarkdownV2 частичная правка ограничена ~3900 символами;
  полный ответ при этом уходит финальным rich-сообщением/чанками.
- До 50 одновременных SSE-подписок gateway (отдельный пул).

## Архитектура

```
Telegram Bot API
  │ polling (getUpdates) via Xray 127.0.0.1:3128
  ↓
Gateway (FastAPI + python-telegram-bot)
  ↓ REST API (Tailscale)
Orchestrator (FastAPI + PostgreSQL)
  ↓ OpenCode HTTP API (Tailscale, basic auth)
OpenCode daemon on the worker machine

Webhook path (prepared, currently disabled):
Telegram → gateway.example.com nginx → Tailscale → Gateway
```

`gateway.example.com` (VDS) с SSL/nginx подготовлен для Telegram webhook и проксирует
его на gateway по Tailscale. Сейчас webhook отключён, gateway работает в
polling-режиме через Xray.

Gateway вызывает только API оркестратора и никогда не пишет в его БД.

## Webhook (подготовлен, временно отключён)

Webhook-код готов, но в production сейчас выключен; активен polling.
Код транспорта: secret-токен, очередь обновлений, дедупликация `update_id`,
`allowed_updates`, `Application.start/stop`.

### Что уже есть в инфраструктуре example.com

Перед выбором ingress стоит переиспользовать готовое:

- `assistant.example.com` — публичный nginx/Fastpanel с Let's Encrypt. Там уже
  работает Telegram webhook `/tg/webhook/<secret>` → core bot на `:3000`,
  с проверкой `X-Telegram-Bot-Api-Secret-Token`.
- `tg-proxy.example.workers.dev` — Cloudflare Worker, проксирующий Bot API.
  Проверено: `/bot<token>/getMe` отвечает `401` от Telegram. PTB поддерживает
  `ApplicationBuilder.base_url(...)`, поэтому worker может заменить Xray для
  исходящих вызовов (`sendMessage`, `setWebhook`, `getWebhookInfo`).
- На VDS уже есть WireGuard: `wg0` (`10.10.66.0/24`, Home Assistant) и `wg1`
  (`10.0.0.0/24`, AI). Можно добавить gateway-host пиром вместо Tailscale.
- `gateway.example.com` — отдельный nginx server block с SSL. Upstream заменён на
  `192.0.2.12:8443` (gateway на gateway-host через Tailscale).

Отсюда четыре реальных варианта:

1. **VDS → Tailscale → gateway-host** (рекомендую): добавить VDS в tailnet,
   nginx upstream `192.0.2.12:8443`, gateway слушает `tailscale0`/`0.0.0.0`.
2. **VDS → WireGuard peer → gateway-host**: добавить gateway-host пиром в `wg0`
   или `wg1`, nginx upstream на его WG-IP. Не трогает Tailscale, но добавляет
   ещё один туннель.
3. **Перенести gateway на VDS**: webhook становится локальным для nginx;
   исходящие — через `tg-proxy`; до оркестратора — Tailscale/WireGuard.
   Чище по ingress, но переезжает state DB и systemd-сервис.
4. **Cloudflare Tunnel до gateway-host**: `cloudflared` на gateway-host,
   публичный hostname вроде `herdr.example.com`, без VDS и без открытых портов.

### 1. Публичный HTTPS-ingress

Выбран и включён вариант 1: VDS `gateway.example.com` → Tailscale → gateway-host.
Gateway на gateway-host слушает `192.0.2.12:8443`. Исторически рассматривались
и другие варианты:

- **VDS `gateway.example.com` + nginx**: nginx терминирует TLS и проксирует
  `/telegram-webhook` на gateway-host по Tailscale. Рабочий FastPanel-конфиг:
  `.fastpanel/gateway.example.com.conf`, upstream `192.0.2.12:8443`.
- **Cloudflare Tunnel** с gateway-host на публичный hostname.
- **Tailscale Funnel** на gateway-host (`tailscale funnel 8443`).

Обязательно:

- валидный TLS-сертификат (Let's Encrypt или доверенный upstream);
- DNS-имя, доступное из интернета;
- открытый 443;
- health/логи nginx и gateway;
- ограничение доступа к `/telegram-webhook` (IP allowlist Telegram + rate limit,
  как в заготовке nginx).

### Вариант 1: VDS → Tailscale → gateway-host (включён)

Выполнено:

1. На VDS установлен Tailscale, машина `ai-vds` в том же tailnet.
2. Gateway на gateway-host слушает `192.0.2.12:8443`.
3. В FastPanel `gateway.example.com` upstream заменён на `192.0.2.12:8443`;
   allowlist Telegram IP и secret-заголовок сохранены.
4. Secret создан на gateway-host. Webhook был включён для проверки; сейчас
   он отключён, активен polling.

Проверка:

```bash
curl -s https://gateway.example.com/health
# {"status":"ok","service":"herdr-gateway",...}

curl -s -o /dev/null -w '%{http_code}\n' https://gateway.example.com/telegram-webhook
# 403 с обычного IP — это ожидаемо (allowlist Telegram)
```

### 2. Конфигурация бота

В `config.yaml`:

```yaml
telegram:
  webhook:
    enabled: true
    url: "https://gateway.example.com/telegram-webhook"
    secret_token: "{file:telegram-webhook.secret}"
    max_connections: 40
    allowed_updates:
      - message
      - callback_query
      - forum_topic_created
      - forum_topic_edited
      - forum_topic_closed
      - forum_topic_reopened
    drop_pending_updates: false
    listen_host: "192.0.2.12"
    listen_port: 8443
```

### Где хранить webhook-секрет

Админка и `assistant_config` на example.com **не нужны**. Это конфиг Node-сервисов,
а gateway — отдельный Python-сервис со своим `~/.config/herdr-gateway/config.yaml`.
Связывать их через БД/шифрование смысла нет.

Секрет хранится только на gateway-host:

```bash
openssl rand -hex 32 > ~/.config/herdr-gateway/telegram-webhook.secret
chmod 600 ~/.config/herdr-gateway/telegram-webhook.secret
```

В конфиге:

```yaml
secret_token: "{file:telegram-webhook.secret}"
```

`{file:...}` уже поддерживается `resolve_file_reference()` и резолвится
относительно `~/.config/herdr-gateway/`. VDS nginx этот секрет **не хранит** и
не проверяет — он просто проксирует заголовок
`X-Telegram-Bot-Api-Secret-Token`. Секрет знают только Telegram и gateway.

Ротация: сгенерировать новый файл, перезапустить gateway (он заново вызовет
`setWebhook`), проверить `getWebhookInfo`.

### 3. Код gateway

Уже реализовано:

- `secret_token` в `TelegramWebhookConfig` с `{file:...}`;
- `set_webhook(..., secret_token=..., allowed_updates=..., max_connections=...)`;
- проверка `X-Telegram-Bot-Api-Secret-Token` (`403` при несовпадении);
- очередь `WebhookProcessor`: endpoint отвечает `200` сразу, обработка идёт
  одним worker-ом;
- дедупликация `update_id` в таблице `processed_updates` (TTL 7 дней);
- `Application.start()`/`stop()` в webhook-режиме;
- `main.py` берёт `listen_host`/`listen_port` из webhook-конфига.

Проверено:

- `getWebhookInfo`: URL `https://gateway.example.com/telegram-webhook`, `pending=0`;
  the FastPanel server block keeps Telegram's keepalive connection open
  (`keepalive_timeout 604800s`) so nginx never closes an idle webhook socket;
- secret-валидация: без/с неверным токеном `403`, с верным и пустым body `400`;
- `drop_pending_updates` после первого переключения выставлен в `false`.

### 4. Переключение и откат

Порядок:

1. Поднять ingress и проверить `curl https://.../health`.
2. Задеплоить код с secret/dedupe.
3. Выставить `webhook.enabled: true`, перезапустить gateway.
4. Проверить `getWebhookInfo` и одно тестовое сообщение в теме.
5. Убедиться, что polling больше не запущен и работает только один инстанс.

Откат:

1. `webhook.enabled: false`.
2. Перезапустить gateway (снова polling).
3. При необходимости `deleteWebhook`.
4. Проверить, что `getUpdates` снова получает обновления.

Исходящие вызовы `sendMessage` всё равно идут через Xray-прокси; webhook
меняет только входящий транспорт Telegram → gateway.

## Установка

```bash
./scripts/setup-gateway.sh --prod
# отредактировать ~/.config/herdr-gateway/config.yaml:
#   orchestrator.api_url: http://192.0.2.10:8000
#   telegram.webhook.enabled: false   # polling (webhook временно отключён)
#   telegram.webhook.url: https://gateway.example.com/telegram-webhook
#   telegram.webhook.secret_token: "{file:telegram-webhook.secret}"
#   telegram.webhook.listen_host: 127.0.0.1
#   telegram.proxy: "http://127.0.0.1:3128"
#   artifacts.path: /home/gateway-host/Projects/SharedArtifacts
read -rsp "Bot token: " T && printf '%s' "$T" > ~/.config/herdr-gateway/telegram-bot.token
chmod 600 ~/.config/herdr-gateway/telegram-bot.token
./scripts/manage-gateway.sh install
./scripts/manage-gateway.sh enable
./scripts/manage-gateway.sh start
```

Токен хранится только в файле с правами 600. В Git он не попадает.

## Конфигурация

Полный шаблон: `config.template.yaml`.

```yaml
telegram:
  bot_token: "{file:telegram-bot.token}"
  proxy: "http://127.0.0.1:3128"   # только для api.telegram.org
  whitelist_user_ids: [1000000001]
  whitelist_chat_ids: [-100...]   # forum group; private chat disabled
  forum:
    enabled: true
    chat_id: -100...
    general_thread_id: 1
    pin_panel: true
  webhook:
    enabled: false
    url: "https://gateway.example.com/telegram-webhook"
    secret_token: "{file:telegram-webhook.secret}"
    listen_host: "127.0.0.1"
    listen_port: 8443
    max_connections: 40

orchestrator:
  api_url: "http://192.0.2.10:8000"
  timeout: 30

stt:
  enabled: true
  service_url: "http://192.0.2.20:9000"
  language: "ru"
  transcriber: "faster_whisper"
  timeout: 60
  max_file_mb: 20

artifacts:
  enabled: true
  path: "/home/gateway-host/Projects/SharedArtifacts"
```

## Состояние

Gateway хранит в SQLite (`~/.local/share/herdr-gateway/state.db`):
- FSM-состояния диалогов;
- `session_topics` — привязка session ↔ Telegram topic;
- `topic_states` — per-topic FSM;
- `topic_status` — id служебного сообщения «Принято/Работаю»;
- `suppressed_sessions` — старые сессии после pane switch, чтобы их события
  не уходили в General;
- подписки на уведомления и throttling;
- курсор событий (timestamp + event_id, persist между рестартами);
- `processed_events` для дедупликации событий;
- `processed_updates` для дедупликации Telegram webhook `update_id`;
- audit log.

При первом запуске или устаревшем курсоре gateway получает snapshot активных
сессий/pending permissions и отправляет краткую сводку, а не проигрывает всю
историю событий. Дубликаты отсекаются по `event_id`.

## Разметка и UX

- Сообщения рендерятся в Telegram MarkdownV2 (`gateway/markdown.py`).
- Если Telegram отклоняет разметку, срабатывает plain-text fallback без
  «сырых» звёздочек.
- В мастерах сессии/бюджета есть «Назад».
- В теме сессии карточка формы: заголовок курсивом, вопрос и варианты жирным,
  варианты разделены переносами; inline-кнопки не поддерживают Markdown.
- При `custom: true` под вариантами есть кнопка «✍️ Свой ответ»; следующий
  текст уходит в форму, а не модели. `/cancel` отменяет ввод.
- Multi-field форма приходит отдельными постами: один вопрос — одно сообщение.
  Ответы копятся в `form_answers`; `reply_form` вызывается один раз, когда
  заполнены все обязательные поля.
- Статус в теме: `✅ Принято!` и `⏳ Работаю ...` на новой строке; сообщение
  тихое и удаляется после ответа/формы/запроса прав.
- Реакции на сообщения пользователя не ставятся: Bot API не умеет ставить
  read-статус на входящее сообщение.
- Все пользовательские ошибки и предупреждения в Telegram — по-русски и с
  короткой рекомендацией, что проверить/сделать; технические детали остаются
  в логах.
- Callback-подтверждение (`answerCallbackQuery`) выполняется best-effort:
  если Telegram уже истёк query id, действие (approve/deny, панель) всё равно
  выполняется.
- Сессии и бюджеты листаются постранично (по 8).
- Часовой пояс меняется в «Настройки → Часовой пояс».
- В карточке завершённой/остановленной сессии есть «Удалить» — сессия уходит
  в архив и исчезает из активного списка; аудит сохраняется.
- «Машины → машина → Аккаунты / авторизация» показывает OpenCode Go credentials
  (без токенов) и позволяет явно активировать аккаунт.
- Provider/model бюджеты доступны в мастере бюджета; для Go используйте token
  бюджеты, а не cost. См. `docs/OPENCODE_GO.md`.
- В чате используется ASCII-график расходов; rich charts — в Web UI/Mini App.

## Голосовой ввод

Голосовые сообщения в теме сессии скачиваются ботом и распознаются
faster-whisper. По умолчанию используется локальный сервис на gateway-host;
резервный вариант — общий STT router на VDS.

```yaml
stt:
  enabled: true
  backend: "local"          # или "remote"
  gateway-host_url: "http://127.0.0.1:9005"
  remote_url: "http://192.0.2.20:9000"
  language: "ru"
  transcriber: "faster_whisper"
  timeout: 60
  max_file_mb: 20
```

Поток:

1. `🎤 Распознаю…` в теме;
2. transcript показывается как `🎤 <текст>`;
3. текст уходит в OpenCode-сессию;
4. дальше работает обычный статус `✅ Принято!` / `⏳ Работаю ...`.

Если STT недоступен, голосовое не отправляется в сессию; текстовый ввод
продолжает работать. Голосовые в General отклоняются.

Переключение backend: изменить `stt.backend` и перезапустить gateway.
Локальный сервис: `src/stt/`, unit `herdr-stt.service`, порт `9005`.

## Секреты и hooks

```bash
./scripts/install-git-hooks.sh
```

Устанавливает native pre-commit hook, который запускает
`scripts/check-secrets.sh`. GitHub Actions не требуется.

## Тесты

```bash
cd src/gateway
source venv/bin/activate
pytest tests/ -q
```

Текущий baseline: 135 passed.

## Systemd

- unit: **user** unit `~/.config/systemd/user/herdr-gateway.service` на
  gateway-host (не системный `/etc/systemd/system/`)
- перезапуск: `systemctl --user restart herdr-gateway` от пользователя
  `gateway-host`, **без `sudo`**; `sudo systemctl restart herdr-gateway`
  даёт `Unit herdr-gateway.service not found`
- логи: `journalctl --user -u herdr-gateway -f`
- health: `curl http://127.0.0.1:8443/health` (polling) или `curl https://gateway.example.com/health` (webhook включён)
- код/venv: `/home/gateway-host/HDD_1000Gb/herdr-gateway/repo`
- в юните переопределён `HOME`:
  `HOME=/home/gateway-host/HDD_1000Gb/herdr-gateway/home`, поэтому конфиг и
  state лежат в
  `/home/gateway-host/HDD_1000Gb/herdr-gateway/home/.config/herdr-gateway/`,
  а не в `/home/gateway-host/.config/`
- `repo` — **не git-клон**, а копия файлов. Источник обновлений — рабочий
  чекаут, синхронизированный Syncthing-папкой `Документы`:
  `/home/gateway-host/sync/Документы/FreeLance/herdr-opencode`

Фактический юнит на gateway-host (лежит вне репозитория, в
`/home/gateway-host/.config/systemd/user/herdr-gateway.service`):

```ini
[Unit]
Description=Herdr Telegram Gateway
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=HOME=/home/gateway-host/HDD_1000Gb/herdr-gateway/home
Environment=PYTHONPATH=/home/gateway-host/HDD_1000Gb/herdr-gateway/repo/src
WorkingDirectory=/home/gateway-host/HDD_1000Gb/herdr-gateway/repo/src
ExecStart=/home/gateway-host/HDD_1000Gb/herdr-gateway/repo/src/gateway/venv/bin/python -m gateway.main
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
```

`src/gateway/herdr-gateway.service` в репозитории — это другой, локальный
вариант для десктопа; на gateway-host он не используется.

### Обновление кода на gateway-host

```bash
SRC=/home/gateway-host/sync/Документы/FreeLance/herdr-opencode/src/gateway
DST=/home/gateway-host/HDD_1000Gb/herdr-gateway/repo/src/gateway
BK=/home/gateway-host/HDD_1000Gb/herdr-gateway/gateway-backup-$(date +%Y%m%d-%H%M%S)

cp -a "$DST" "$BK"
rsync -a --exclude venv --exclude __pycache__ --exclude state --exclude '*.pyc' \
  "$SRC/" "$DST/"

systemctl --user restart herdr-gateway
sleep 3
systemctl --user is-active herdr-gateway
curl -s http://127.0.0.1:8443/health; echo
```

`venv`, `state` и `__pycache__` не трогаем: они живут только в `repo`.
Перед обновлением дождись, пока Syncthing догонит рабочий чекаут
(`needItems: 0`), иначе скопируется старая версия.

- Bot API и long polling используют **разные** пулы соединений (32 и 2),
  поэтому залипший `getUpdates` не занимает соединения для отправки
- watchdog раз в 30 с дергает `getMe`; после 3 ошибок подряд сначала
  пересоздаёт HTTP-клиенты прямо в живом процессе (soft reset), и только если
  свежие клиенты тоже не отвечают — завершает процесс, а systemd поднимает его
  с чистым пулом
- второй watchdog следит за `pending_update_count`; пока обработчик апдейта
  выполняется, рестарт откладывается, чтобы не потерять действие пользователя
  (но не дольше 3 минут)
- одиночный провал пробы пишется в журнал как INFO, WARNING начинается со
  второго подряд; `/health` отдаёт состояние обоих watchdog'ов — время
  последней успешной пробы, серию провалов, число soft reset'ов и последнюю
  ошибку
- если после ребута прокси Xray ещё не отвечает, gateway не уходит в
  restart loop, а ждёт Telegram с backoff до 60 с
- `gateway.example.com` (VDS) подготовлен для Telegram webhook; сейчас webhook
  отключён, gateway работает в polling. VDS также оставлен под Web UI
- Ручное удаление темы пользователем Bot API не сообщает; архив делать через
  pinned-панель или `/archive`
