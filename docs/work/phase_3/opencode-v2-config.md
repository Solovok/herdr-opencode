# OpenCode v2: конфигурация, ключ через внешний файл, сервис

**Статус:** проверено на практике 2026-10-21, OpenCode v2.0.32, провайдер tkbk.

## 1. Формат конфига (v2)

Файл: `~/.config/opencode/opencode.json`

```json
{
  "providers": {
    "tkbk": {
      "name": "TKBK Claude",
      "package": "@opencode/ai/providers/anthropic",
      "settings": {
        "baseURL": "https://api.tkbk.online/v1",
        "apiKey": "{file:tkbk.key}"
      },
      "models": {
        "": { "name": "the model 5.5" }
      }
    },
    "tkbk-gpt": {
      "name": "TKBK GPT",
      "package": "@opencode/ai/providers/openai-compatible",
      "settings": {
        "baseURL": "https://api.tkbk.online/v1",
        "apiKey": "{file:tkbk.key}"
      },
      "models": {
        "gpt-6.1-sol": { "name": "GPT-6.1 Sol" },
        "deepseek-v4-pro": { "name": "DeepSeek V4 Pro" }
      }
    }
  },
  "model": "tkbk/"
}
```

### Отличия v2 от v1

| v1 | v2 |
|----|----|
| `provider` (ед. ч.) | `providers` (мн. ч.) |
| `npm: "@ai-sdk/anthropic"` | `package: "@opencode/ai/providers/anthropic"` |
| `options` | `settings` |
| `api` | `settings.baseURL` |

`package` — runtime-пакет провайдера. Доступные:
- `@opencode/ai/providers/anthropic`
- `@opencode/ai/providers/anthropic-compatible`
- `@opencode/ai/providers/openai-compatible`
- `@opencode/ai/providers/openai`
- `@opencode/ai/providers/google`, `google-vertex`, `azure`, `amazon-bedrock`, `openrouter`, `xai`

### Структура провайдера

```jsonc
{
  "providers": {
    "<id>": {
      "name": "Отображаемое имя",
      "env": ["ENV_VAR"],           // переменные для credentials
      "package": "@opencode/ai/providers/...",
      "canonical": "<built-in-id>", // наследовать от встроенного
      "settings": { },              // baseURL, apiKey, таймауты, transport
      "headers": { },               // доп. HTTP заголовки
      "body": { },                  // поля JSON-тела запроса
      "models": { }
    }
  }
}
```

Полезные `settings`: `baseURL`, `apiKey`, `timeout`, `headerTimeout`, `chunkTimeout`, `encoding` (`zstd`|`gzip`|`none`), `transport` (`http`|`websocket`).

## 2. Ключ через внешний файл

**Почему не `{env:...}`:**
- OpenCode не читает `.env`-файлы вообще
- Подстановка `{env:VAR}` берёт переменную из окружения **процесса**, а конфиг читает фоновый сервис, а не CLI
- Незаданная переменная молча заменяется пустой строкой → ошибка `Invalid API key`, без указания причины

**Рабочий способ — `{file:...}`:**

```bash
printf '%s' 'cr_ваш_ключ' > ~/.config/opencode/tkbk.key
chmod 600 ~/.config/opencode/tkbk.key
```

В конфиге:

```json
"apiKey": "{file:tkbk.key}"
```

- Относительный путь разрешается от каталога конфига (`~/.config/opencode/`)
- Поддерживаются абсолютные пути и `~/`
- Отсутствующий файл → пустая строка (тоже молча)
- Ключ не попадает в конфиг, но файл всё равно держать вне Git и бэкапов

## 3. Сервис (фоновый демон)

OpenCode работает как CLI + фоновый сервер. Сервер запускается один раз и переиспользуется всеми сессиями.

```bash
opencode service status    # URL сервера
opencode service start
opencode service restart
opencode service stop
opencode service get       # текущая конфигурация (JSON)
opencode service set cors <origin>
opencode service unset cors
```

### Ключевые следствия

1. **Сервер держит своё окружение.** Переменные, экспортированные в новом шелле, до уже запущенного сервера не доходят. Изменения env требуют `opencode service restart`.
2. **Изменение конфигурации сервиса останавливает демон.** Следующий старт подхватывает новую конфигурацию.
3. **Конфиг читает сервер, а не CLI.** Поэтому `{file:...}` работает всегда (путь не зависит от окружения), а `{env:...}` — только если переменная была в окружении при старте демона.

Проверка окружения работающего сервера (только имена переменных):

```bash
PID=$(pgrep -f "opencode serve --service")
tr '\0' '\n' < /proc/$PID/environ | cut -d= -f1 | grep -i anthropic
```

## 4. Диагностика

| Симптом | Причина |
|---------|---------|
| `Invalid API key` | пустой `apiKey` — переменная не подставилась |
| `Not Found` | неверный `baseURL` (лишний/недостающий путь) |
| Ответ от Nemotron / бесплатной модели | сработал fallback: настроенная модель недоступна |
| Конфиг «не применился» | работает старый фоновый сервер — `opencode service restart` |

Логи:

```bash
opencode --standalone --print-logs --log-level debug 2>&1 | tee /tmp/opencode-debug.log
```

`--standalone` поднимает приватный сервер вместо фонового — удобно для чистой диагностики.

## 5. Fallback

По документации: если настроенная модель недоступна, OpenCode переходит к «новейшей доступной поддерживаемой модели».

Отключение — очистить список моделей встроенного провайдера `opencode`:

```json
"providers": {
  "opencode": { "models": {} }
}
```

Проверено: после этого вместо молчаливого переключения на Nemotron появляется явная ошибка. Цена — при недоступности основного провайдера работать нельзя вообще (что и требуется по спецификации проекта: никакого автоматического fallback).
