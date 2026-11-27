# Herdr session plugin

Плагин Herdr 0.9.5+: popup-меню управления сессией. Открывается по
`prefix+h` (настраивается) и не зависит от того, запущен ли OpenCode.

## Что умеет

- статус сессии: проект, логическая сессия, OpenCode id, машина,
  generation, pane, отложенный перенос;
- перенос на другую машину;
- если машина offline — «Архивировать», «Перенести, когда включится»,
  «Отмена»;
- история архивных сессий и восстановление из snapshot;
- повтор/отмена отложенного восстановления;
- архив текущей сессии с двойным подтверждением.

## Установка

```bash
herdr plugin link /opt/herdr-opencode/src/herdr-plugin-session
herdr plugin list
herdr plugin action list --plugin herdr.session
```

Добавь привязку в `~/.config/herdr/config.toml`:

```toml
[[keys.command]]
key = "prefix+h"
type = "plugin_action"
command = "herdr.session.menu"
description = "Herdr session menu"
```

Применить без перезапуска:

```bash
herdr server reload-config
```

Нажми `prefix+h` в нужной pane.

## Настройки

Файл конфигурации плагина:

```bash
herdr plugin config-dir herdr.session
# ~/.config/herdr/plugins/config/herdr.session/config.json
```

```json
{
  "orchestrator_url": "http://192.0.2.10:8000/api/v1",
  "auto_restore": true,
  "timeout_seconds": 15,
  "machine_id": "desktop"
}
```

`machine_id` обязателен, если на разных машинах могут совпадать pane id
(например, `w1B:p1` есть и на десктопе, и на ноуте). Popup передаёт его в
`GET /sessions/by-pane/{pane_id}?machine_id=...`.

Если файла нет, используются значения по умолчанию.

## Как это устроено

- `herdr-plugin.toml` объявляет action `menu` и popup-pane `menu`.
- `action_open.py` по action вызывает
  `herdr plugin pane open --plugin herdr.session --entrypoint menu`.
- `menu.py` — curses-меню. Оно получает контекст через
  `HERDR_PLUGIN_CONTEXT_JSON` (`focused_pane_id`), находит логическую
  сессию через `GET /sessions/by-pane/{pane_id}` и вызывает API
  оркестратора.
- `api.py` — stdlib HTTP-клиент; `format.py` — русские подписи;
  `ui.py` — curses-примитивы (select/alert/confirm).

Никаких внешних Python-зависимостей нет, кроме стандартной библиотеки и
`python3` в `PATH`.

## Русская раскладка

Префикс Herdr (`ctrl+b`) не зависит от раскладки, а клавиша после него —
зависит. Скрипт добавляет кириллические алиасы для основных биндингов и для
`herdr.session.menu`:

```bash
cd /opt/herdr-opencode
python3 scripts/enable-herdr-ru-keys.py
herdr server reload-config
herdr config check
```

После этого работают оба варианта: `prefix+c` и `prefix+с`, `prefix+n` и
`prefix+т`, `prefix+р` и т.д.

`prefix+h`/`prefix+р` заняты меню Herdr, поэтому `focus_pane_left`
переведён на `prefix+left`. Остальные направления остаются `h/j/k/l` и
`р/о/л/д`.

Скрипт идемпотентен: блок в `config.toml` помечен маркерами, перед
изменением создаётся backup.

## Ограничения

- Ошибки оркестратора переводятся на русский и разбиваются на строки;
  в popup видна и причина, и короткая рекомендация.
- Это **не** пункт в штатном ПКМ-меню Herdr. В Herdr 0.9.5 контекстные
  меню захардкожены, а plugin v1 не поддерживает runtime-регистрацию
  действий в них. Popup по `prefix+h` — официально поддерживаемый
  аналог. Upstream-предложение по ПКМ-меню подготовлено отдельно.
- Popup не получает `HERDR_PANE_ID`; pane берётся из
  `HERDR_PLUGIN_CONTEXT_JSON.focused_pane_id`.
- Перенос и архив закрывают pane, поэтому popup завершает работу после
  успешного действия.
- Восстановление — из snapshot, не live-миграция.
- Оркестратор без токен-авторизации, доступен только по Tailscale.

## Тесты

```bash
cd src/herdr-plugin-session
python3 -m unittest discover -s tests -v
```

Покрыты HTTP-клиент, ошибки, форматирование и сценарии меню.
