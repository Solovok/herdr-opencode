# План: стриминг ответов и rich messages в Telegram

**Статус:** rich-финал, SSE-стриминг в темах, tool-статусы и private-chat drafts реализованы и задеплоены.
**Дата:** 2026-11-16.

## Зачем

До изменений gateway не стримил ответ: оркестратор раз в несколько секунд
опрашивал OpenCode, складывал готовые сообщения в БД, а gateway отправлял их
в тему. Форматирование — `src/gateway/markdown.py`: экранировать всё, затем
восстановить `*bold*`, `_italic_`, `~strike~` и бэктики. Таблиц, ссылок,
цитат, spoiler’ов и вложенных списков там нет. Длинные ответы резались по
3900 символов из-за лимита обычного Telegram-текста 4096.

Нужно:

- стримить ответ по мере генерации;
- нормально рендерить Markdown: заголовки, списки, таблицы, code-блоки, ссылки,
  цитаты, spoiler’ы, `<details>`;
- не упираться в 4096 символов;
- сохранить fallback для старых клиентов/ошибок Telegram.

## Возможности Bot API (2026-11)

- `sendRichMessage` — rich-сообщение до 32 768 символов, до 500 блоков,
  до 20 колонок в таблице; поддерживает заголовки, списки, таблицы, code,
  цитаты, `<details>`, spoiler’ы, формулы, media, inline-кнопки.
- `sendRichMessageDraft` — стриминг частичного rich-сообщения. Draft временный,
  в конце всё равно нужен `sendRichMessage`.
- `sendMessageDraft` — стриминг частичного обычного текста, 0–4096 символов.
- `editMessageText` принимает `rich_message`, то есть rich-сообщение можно
  обновлять.

Ограничение: draft-методы по документации предназначены для **private chat**.
Для форум-темы (текущий режим herdr) стриминг делаем через throttled
`editMessageText` с `rich_message`.

## Целевая архитектура

```
OpenCode SSE /event
        ↓
Orchestrator StreamHub (один upstream на машину)
        ↓  SSE /sessions/{id}/stream
Gateway StreamManager
        ↓
Telegram: одно сообщение на ответ, throttled edit, финал — rich
```

- **Оркестратор** держит один SSE-поток OpenCode на машину и раздаёт события
  подписчикам по runtime session id. Промежуточные дельты — эфемерные, в
  БД/event bus не пишем. В БД попадают только финальные сообщения и ключевые
  события.
- **Gateway** держит одно сообщение на текущий ответ ассистента. Обновляет его
  не на каждый токен, а раз в 1–2 секунды, с учётом `RetryAfter` и
  «message is not modified».
- **Финал** — `sendRichMessage` или `editMessageText` с `rich_message.markdown`.
- **Private chat** — используется `sendRichMessageDraft` с финальным
  `sendRichMessage`.
- **Форум-темы** — edit-based стриминг.
- **Fallback**: rich → MarkdownV2 → plain text.

## Реализовано (2026-11-16)

- **Rich-финал.** `sendRichMessage` с block-aware splitting, code-fence/table
  preservation, sanitize actionable HTML и fallback MarkdownV2/plain. UI-карточки
  остались на MarkdownV2.
- **SSE-стриминг.** `OpenCodeAdapter.stream_events()` читает `/api/event`;
  `StreamHub` держит один upstream на машину и раздаёт события по runtime
  session id; `GET /api/v1/sessions/{id}/stream` отдаёт SSE gateway.
- **Темы.** Одно rich-сообщение на ответ, throttled `editMessageText`,
  финальный rich-рендер, dedupe по `runtime_message_id`; при сбое финал
  отправляет poller.
- **Private chat.** `sendRichMessageDraft` + финальный `sendRichMessage`;
  chat-mode сессии находятся через `UserState`, poller не дублирует финал.
- **Tool-статусы.** `🔧 <tool>…` → `✅ <tool>` / `⚠️ <tool>`; финальный ответ
  содержит только текст ответа.
- **Надёжность.** `message is not modified` = success; pump-задача отделяет
  Telegram I/O от SSE; финализация ждёт in-flight отправку; reconnect backoff
  сбрасывается; отдельный пул SSE-соединений.
- **Файлы:** `src/gateway/rich.py`, `src/gateway/streaming.py`,
  `src/orchestrator/app/services/stream_hub.py`, `src/orchestrator/app/api/routes.py`.
- **Тесты:** gateway 172, orchestrator 75 (+17 прежних DB-ошибок
  `test_usage_service`); реальные проверки OpenCode SSE и Bot API rich/draft.

Осталось из этапов ниже: полный лог инструментов в `<details>` и метрики
времени до первого сообщения/числа edits. Это не блокирует текущую работу.

## Этапы

1. **Rich-финал без стриминга.**
   - Добавить рендер финального ответа модели в rich markdown.
   - Оставить текущий MarkdownV2 только для коротких UI-сообщений.
   - Резать длинные ответы по границам блоков, а не по символам.
   - Тесты: таблицы, code-fences, ссылки, списки, цитаты, очень длинный ответ.

2. **Стриминг в private chat.**
   - `sendRichMessageDraft`/`sendMessageDraft` за флагом.
   - Один draft на ответ, `draft_id` стабильный.
   - Финальный `sendRichMessage`; удаление/замена draft.
   - Ограничение частоты обновлений и обработка `RetryAfter`.

3. **Стриминг в форум-темах.**
   - Одно обычное/rich-сообщение на ответ.
   - Throttled `editMessageText` раз в 1–2 секунды.
   - «Безопасный частичный Markdown»: закрывать открытые code-fences,
     не отправлять половину таблицы, не ломать списки.
   - Финальный rich-рендер по полному тексту.

4. **Tool calls и интерактив.**
   - Компактная строка статуса инструмента.
   - Полный лог инструментов — в `<details><summary>Инструменты</summary>…</details>`.
   - Permissions/forms — финальное сообщение с inline-кнопками; стриминг не
     должен мешать интерактиву.

5. **Надёжность и раскатка.**
   - Coalesce дельт, backpressure, отбрасывание промежуточных обновлений при
     медленном Telegram.
   - Метрики: время до первого сообщения, число edits, ошибки parse, fallback.
   - Тесты с фейковым SSE, без живых моделей.
   - Флаг включения/отключения стриминга.

## Политика форматирования

- Ответы модели — rich markdown (`InputRichMessage.markdown`).
- UI-карточки и короткие статусы — MarkdownV2 или HTML, но через нормальный
  конвертер, а не regex-восстановление.
- Экранировать литеральный текст; код — отдельно; ссылки — явно.
- Санитизировать HTML/неподдерживаемые конструкции, если модель их прислала.
- При ошибке rich-рендера — fallback на MarkdownV2, затем plain text.

## Acceptance

- Таблицы, code-блоки, списки и ссылки отображаются корректно.
- Ответ длиннее 4096 символов не режется посередине code-блока/таблицы.
- В форум-теме ответ обновляется по мере генерации, без duplicate-сообщений.
- В private chat работает draft-стриминг (если включён).
- При ошибке Telegram сообщение всё равно доставляется (fallback).
- Соблюдаются лимиты edits/сообщений; `RetryAfter` обрабатывается.
- Существующие UI-карточки и кнопки не сломаны.

## Открытые вопросы

- Включать ли draft-стриминг в private chat сразу или после стабилизации
  topic-стриминга.
- Показывать ли tool-calls всегда или только в «подробном» режиме.
- Нужен ли отдельный статус «думаю» для rich-сообщений.
