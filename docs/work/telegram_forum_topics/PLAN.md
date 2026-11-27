# Telegram Forum Topics: переход на одну тему на сессию

**Статус:** план согласован, реализация начата (foundation).  
**Дата:** 2026-10-27.

## Цель

Сделать Telegram forum supergroup **зеркалом Herdr-сессий**:

- General — системные сообщения и общее управление.
- Одна тема = одна логическая сессия.
- Обычный текст в теме уходит в OpenCode-сессию.
- Ответы модели, permissions и вопросы приходят в ту же тему.
- Переименование темы меняет только отображение, не привязку.
- Pane без логической сессии в Telegram не дублируется.
- При создании сессии автоматически создаются pane и тема.
- При transfer тема остаётся, pane переезжает.
- Архив/история позволяют восстановить сессию на выбранной машине.
- Архив удаляет тему; восстановление создаёт новую.

## Принятые решения

1. **Группа:** forum supergroup, General topic один. Полный переход, private chat
   как рабочий режим больше не используется.
2. **Тема = сессия.** Mapping хранится по `chat_id + message_thread_id`, не по
   названию.
3. **Автосоздание:** при создании logical session создаются pane и тема.
   Название по умолчанию: `project · machine · short`.
4. **Ручное переименование** темы разрешено; привязка не ломается. Бот не
   перезаписывает пользовательское имя без команды.
5. **Ручная тема:** бот сразу запускает мастер в этой теме:
   проект → машина → новая сессия / восстановить из истории / привязать
   существующий OpenCode pane.
6. **Pane без сессии** не создаёт тему и не отображается в Telegram.
7. **Существующие OpenCode panes импортируются** в logical sessions и темы.
8. **Архив:** тема удаляется, pane закрывается, сессия сохраняется в истории.
   Восстановление создаёт новую тему.
9. **Удаление темы:** только через slash-команду, pinned-меню или General.
   Ручное удаление темы не поддерживается как штатный путь.
10. **Обычный текст в теме** — сообщение модели. Управление — только
    slash-команды и inline-кнопки.
11. **Pinned-панель:** у каждой темы закреплённое сообщение с inline-кнопками.
    Telegram не поддерживает отдельную persistent-клавиатуру на тему;
    reply-клавиатура общая на чат.
12. **General** содержит только:
    статус, машины, проекты, историю/архив, новую сессию, новый проект,
    расходы, бюджеты, настройки.

## Ограничение Telegram Bot API

В Bot API есть `forum_topic_created`, `forum_topic_edited`,
`forum_topic_closed` и `forum_topic_reopened`, но **нет события
`forum_topic_deleted`** и нет метода списка тем.

Следствие: ручное удаление темы пользователем нельзя обнаружить мгновенно.
Принятое решение — не удалять темы вручную; архивировать только через бота.
Если тема всё же удалена, бот узнает об этом при следующей отправке
(`message thread not found`) и переведёт сессию в архив.

## Архитектура

```text
Telegram forum
  General topic
    системные уведомления, проекты, история, меню
  Session topic
    plain text -> OpenCode session
    assistant/permissions/forms -> same topic
    pinned inline panel + slash commands
```

### Gateway state

Новые таблицы SQLite gateway:

```text
session_topics(
  chat_id, thread_id, session_id UNIQUE,
  project_id, machine_id, pane_id,
  title, state, created_at, closed_at
)

topic_states(
  chat_id, thread_id,
  state, data,
  PRIMARY KEY(chat_id, thread_id)
)
```

`UserState` остаётся только для legacy/private, в forum-режиме не используется.

### Topic lifecycle

- create: `createForumTopic` → `pinChatMessage` с панелью → запись mapping.
- rename: `editForumTopic`; session title не меняется.
- archive: закрыть pane → удалить тему → `session.archived_at`.
- restore: перенести/открыть runtime → создать новую тему → pane → панель.
- transfer: тема не меняется; обновляется machine/pane, в тему пишется
  системное сообщение.
- manual topic: `forum_topic_created` или первое сообщение в неизвестной теме
  запускает мастер.

### Уведомления

`message_thread_id` добавляется во все сообщения, относящиеся к сессии:
assistant messages, permissions, forms, completion, transfer, errors.
General получает только системные/глобальные события.

### Команды

General:

```text
/start /help /status /machines /projects /history
/new /newproject /usage /budgets /settings
```

Session topic:

```text
/status /pause /resume /stop /complete /sync
/transfer /archive /rename /info
```

Плюс pinned-панель с теми же действиями.

### Существующие panes

Импорт выполняется по кнопке/мастеру:

1. helper показывает panes, в которых есть OpenCode agent;
2. OpenCode API отдаёт sessions (title, cwd);
3. бот предлагает совпадения по title/cwd;
4. пользователь подтверждает;
5. создаётся logical session, mapping, тема, pinned-панель.

Если однозначного совпадения нет — пользователь выбирает сессию вручную.
Shell/agent panes без OpenCode-сессии не импортируются.

## Этапы

### Этап 1. Foundation (текущий)

- [x] план сохранён;
- [x] config: `telegram.forum.enabled`, `chat_id`, `general_thread_id`;
- [x] DB models `session_topics`, `topic_states`;
- [x] сервис тем и pinned-панели;
- [x] `/id` для получения chat/thread ID;
- [x] исправление меню (`herdr` callback, единое main menu);
- [x] тесты foundation.

**Текущий статус (2026-10-28):** forum-режим включён. `chat_id=-1000000000001`,
General = 1. Импортированы 3 существующих OpenCode pane (system, mes,
herdr-opencode); для них созданы темы 20, 22, 24. Private-режим отключён
через `whitelist_chat_ids`.

Дополнительно внедрено после первого запуска:

- cursor событий: `timestamp + event_id` (не застревает на одинаковых timestamp);
- assistant-сообщения, созданные пустыми и заполненные позже, доставляются;
- сообщения пользователя из pane идут в тему с `👤`;
- все сообщения темы рендерятся в MarkdownV2;
- tool-сообщения не пересылаются;
- Flood control retry;
- формы: inline-кнопки вариантов, длинные описания, без кнопки «Детали»;
- формы: свободный ответ при `custom: true`, текстовое поле без options,
  `/cancel` для отмены ввода;
- permission request показывает все resources, без `[:5]`;
- General полностью изолирован: `/new`, `/machines` и другие General-команды
  в теме отвечают «доступно только в General», `menu:*` callbacks блокируются;
- уведомления в теме используют `tpanel`-кнопки, а не General-карточки;
- pane follow: `pane_sync` каждые 3s читает заголовок `OC | <title>`, находит
  сессию OpenCode и перепривязывает тему при `ctrl+p → Switch session`;
- неизвестная сессия импортируется, старая подавляется и не уходит в General;
- если целевая сессия уже открыта в другой теме, текущая тема получает
  уведомление со ссылкой и не закрывается;
- статус сообщения: `✅ Принято!` → `⏳ Работаю ...`; удаляется после ответа,
  формы или запроса прав; создаётся только для сообщений из Telegram.

**Ограничение:** ручное удаление темы пользователем Bot API не сообщает;
штатный путь — archive через pinned-панель или `/archive`.

### Этап 2. Forum transport

- [x] forum config + whitelist группы;
- [x] создание/удаление/переименование тем;
- [x] General routing и per-topic plain-text chat;
- [x] notifications с `message_thread_id`;
- [x] pinned-панель с отдельными callback-действиями;
- [x] тема создаётся при новой сессии; pane создаётся автоматически.
- [x] pane без OpenCode-сессии (открыт TUI, промпт не отправлен) не импортируется;
  тема появляется после первого отправленного сообщения.

### Этап 3. Сессия ↔ тема

- [x] автосоздание темы при сессии;
- [x] auto-pane + topic;
- [x] transfer без смены темы (pane переносится);
- [x] archive/restore;
- [x] pinned-панель.

### Этап 4. Ручная тема и импорт panes

- [x] wizard на `forum_topic_created`;
- [x] fallback на первое сообщение в неизвестной теме;
- [x] импорт существующих OpenCode panes (`POST /import/panes`, `/import`);
- [x] автоматическое создание проектов по cwd для неизвестных panes;
- [ ] ручное подтверждение mapping в wizard (сейчас импорт автоматический).

### Этап 5. История/архив/General

- [x] исторический список `menu:history`;
- [x] restore на машине (создаёт новую тему);
- [x] archive удаляет тему и сохраняет историю;
- [x] упрощённое General-меню;
- [x] private-режим отключён через `whitelist_chat_ids` группы.

### Этап 6. Тесты и rollout

- [x] unit: topic storage, topic create/send/rename/archive;
- [x] forum mode включён; созданы темы для импортированных panes;
- [x] integration: параллельные сессии, permissions, transfer (базовый smoke);
- [x] manual: rename, archive/restore, форма с inline-выбором;
- [x] manual: свободный ответ формы, статус доставки/работы;
- [x] manual: follow за `ctrl+p` (pane → сессия → тема);
- [x] closed pane: detach + notice «Открыть» / «В архив»;
- [x] voice: faster-whisper в теме (VDS STT router) → текст в сессию;
- [ ] полная проверка после reboot;
- [x] multi-field формы: каждый вопрос отдельным постом, ответы копятся
  в `form_answers` и отправляются одним `reply_form`;
- [ ] webhook вместо polling: код и ingress готовы, но webhook временно
  отключён из-за таймаутов Telegram → VDS; активен polling.
  См. `src/gateway/README.md`.

## Telegram setup (ручные шаги)

1. Создать **private supergroup**.
2. Включить **Topics**.
3. Добавить бота, сделать администратором.
4. Выдать права:
   - Manage Topics;
   - Delete Messages;
   - Pin Messages;
   - Read Messages.
5. В BotFather:
   - `/setprivacy` → **Disable** (бот должен видеть обычный текст в темах);
   - проверить, что groups разрешены.
6. В General отправить `/id` — получить `chat_id` и `general_thread_id`.
7. Создать тестовую тему и отправить в неё `/id` — получить `thread_id`.
8. Прислать: `chat_id`, `general_thread_id`, `thread_id` тестовой темы,
   username бота и подтверждение прав.

## Acceptance criteria

- Новая сессия создаёт pane и тему.
- Две параллельные сессии не смешивают сообщения.
- Permission/вопрос приходит в тему своей сессии.
- Переименование темы не ломает привязку.
- Transfer оставляет тему и переносит pane.
- Архив удаляет тему и сохраняет историю.
- Restore создаёт тему, переносит историю и открывает pane.
- Pane без OpenCode-сессии не появляется в Telegram.
- General не содержит per-session шума.
- `/id` и меню работают без «Неизвестное меню».
