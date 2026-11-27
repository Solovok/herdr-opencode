# OpenCode Go: подписка, модели и лимиты

**Статус:** поддержано на уровне runtime и каталога моделей; план-квота Go API не
отдаёт, поэтому лимиты контролируются через provider/model бюджеты.

## Авторизация

OpenCode Go — это OAuth-интеграция OpenCode Console (device flow). Авторизация
живёт **в OpenCode-сервере на рабочей машине**, не в оркестраторе:

```bash
opencode auth login
opencode auth list
```

`opencode auth list` показывает сохранённые credentials (например, `Personal`,
`Konstantin`). Сервер сам обновляет access token по refresh token.

Оркестратор и gateway **не хранят** OAuth access/refresh токены и не умеют
запускать device-flow. При истечении авторизации нужно повторить
`opencode auth login` на машине с OpenCode.

### Просмотр и выбор аккаунта

В Telegram:

**Машины → машина → «Аккаунты / авторизация»**

Показываются только безопасные метаданные: label, org, email, тип, срок
действия, active. Access/refresh токены никогда не возвращаются и не логируются.

Кнопка «Активировать» явно переключает credential через OpenCode API
(`POST /api/credential/{id}/activate`). Автоматического переключения аккаунтов
нет — это соответствует принципу no-automatic-fallback.

## Модели

`GET /api/model` OpenCode отдаёт все модели, включая:

- `opencode-go/*` — модели подписки Go;
- `opencode/*` — OpenCode Console;
- провайдеры, подключённые ключами (например, `tkbk/*`).

Оркестратор:

- `GET /machines/{id}/providers` — провайдеры runtime; метаданные зеркалятся в
  таблицу `providers` без settings/headers/секретов;
- `GET /machines/{id}/models` — модели с `provider_id`, `provider_name`,
  `limit.context`, `limit.output`, `cost`;
- `GET /machines/{id}/auth` — безопасные метаданные credentials.

В мастерe новой сессии теперь два шага:

1. выбор провайдера (`opencode-go`, `opencode`, `tkbk`, …);
2. выбор модели с пагинацией; в кнопке видны контекст и списочная цена
   `~$X/100K`.

Цены в `/api/model` — списочные. Для подписки Go они могут не означать
реальную тарификацию, поэтому **для лимитов Go лучше использовать token-бюджеты,
а не cost-бюджеты**.

## Лимиты

Что известно и поддержано:

- контекст и max output каждой модели — показываются в каталоге и учитываются
  самим OpenCode;
- usage по токенам/стоимости пишется из runtime;
- можно создать бюджет с областью `provider` (`opencode-go`) или `model`
  (`deepseek-v4.1-flash`), ресурс `tokens` или `cost`.

Пошагово в Telegram:

1. `/newbudget` → **Provider** → **OpenCode Go**;
2. тип лимита → **Токены** (для Go рекомендуется именно он);
3. лимит, период → **Создать**.

Аккаунт Go переключается глобально для OpenCode-сервера: выберите нужный
credential в «Аккаунты / авторизация» **до** запуска сессии. Отдельного
per-session выбора credential OpenCode API не предоставляет.

Чего нет:

- OpenCode API не отдаёт остаток план-квоты Go (сколько запросов/токенов
  осталось на подписке). Поэтому автоматического `quota_exhausted` по плану Go
  нет.
- Когда лимит Go исчерпан, OpenCode возвращает ошибку; сессия получает
  `failed`, gateway присылает уведомление. Автоматического переключения на
  API-key модель нет.

## Команды и API

- `GET /machines/{id}/providers`
- `GET /machines/{id}/models`
- `GET /machines/{id}/auth`
- `POST /machines/{id}/auth/{credential_id}/activate`
- `POST /usage/budgets` с `budget_type=provider|model`, `provider_id`/`model_id`

## Безопасность

- OAuth токены остаются в OpenCode; наружу отдаются только label/org/email/
  expiry/active.
- `/api/provider` settings/headers не сохраняются и не возвращаются.
- Переключение credential — только явное действие пользователя из whitelist.
- При ошибке авторизации/лимита — явный fail, без автоматического fallback.
