# herdr-opencode

**Пульт управления в Telegram и мультимашинный оркестратор для AI-агентов на OpenCode.**

`herdr-opencode` объединяет машины с [Herdr](https://herdr.dev) и
[OpenCode](https://opencode.ai) в одно рабочее пространство: сессии
импортируются из терминальных панелей, управляются из тем Telegram-форума и
могут переезжать между машинами. У каждой сессии своя рабочая папка, модель,
бюджет и история.

> 🇬🇧 [English version](README.md)

## Что умеет

- **Telegram как пульт** — одна тема форума на сессию: текст, голос, файлы,
  ответы на запросы разрешений и вопросы агента, живой стриминг ответа.
- **Несколько машин** — control node общается с воркерами через Tailscale;
  Herdr держит панели, OpenCode — агента.
- **Перенос сессий** — сессия переезжает на другую машину по кооперативному
  lease-протоколу с сохранением истории и рабочего дерева.
- **Файлы в обе стороны** — владелец присылает документ в тему, агент читает
  его локально; результаты агент отправляет через `send_document`.
- **Бюджеты и usage** — лимиты по провайдерам, аккаунтам и моделям.
- **Безопасность** — правила разрешений, редактирование секретов,
  symlink-safe работа с файлами, watchdog для Telegram-соединения.

## Архитектура

```
        Telegram (темы форума, голос, файлы)
                       │
                ┌──────▼───────┐
                │   gateway    │  бот, темы, стриминг, файлы
                └──────┬───────┘
                       │ HTTP (Tailscale)
                ┌──────▼───────┐
                │ orchestrator │  сессии, события, бюджеты, перенос
                └──────┬───────┘
             ┌─────────┴─────────┐
      ┌──────▼──────┐     ┌──────▼──────┐
      │  worker A   │     │  worker B   │
      │ Herdr +     │     │ Herdr +     │
      │ OpenCode +  │     │ OpenCode +  │
      │ helper      │     │ helper      │
      └─────────────┘     └─────────────┘
```

**Control node** запускает оркестратор и gateway. Каждый **worker** — Herdr,
OpenCode и machine helper. Все машины в одном tailnet Tailscale; helper доступен
только через него.

## Требования

| Компонент | Версия |
|---|---|
| Herdr | ≥ 0.9.5 |
| OpenCode | V2 (≥ 2.2) |
| Python (оркестратор, helper) | 3.11+ |
| PostgreSQL | 16 |
| Docker + Compose (control node) | актуальный |
| Tailscale | на каждой машине |
| ОС | Linux (control node и worker), macOS (worker) |

Herdr ставится отдельно с <https://herdr.dev> (есть Homebrew). OpenCode —
с <https://opencode.ai>.

## Статус

**v0.1 в разработке.** Код готовится к установке одной командой:

- [x] слой конфигурации и обезличенные значения по умолчанию
- [x] плагины OpenCode в репозитории (`plugins/opencode/`)
- [ ] control node через `docker compose`
- [ ] интерактивный установщик и `doctor`
- [ ] установщик воркера (systemd / launchd)
- [ ] clean-room smoke-тест в CI
- [ ] quick start на английском и русском

До появления установщика репозиторий — это исходники: смотри [`docs/`](docs/)
и README компонентов. До `v0.1.0` возможны ломающие изменения.

## Структура репозитория

```
src/orchestrator/     API оркестратора сессий (FastAPI, PostgreSQL)
src/gateway/          Telegram gateway (python-telegram-bot, SQLite)
src/machine_helper/   helper машины: панели, git, файлы
src/adapters/         адаптеры OpenCode и провайдеров
plugins/opencode/     плагины OpenCode, поставляемые с проектом
scripts/              установка и обслуживание
lib/                  shell-хелперы для сессий и lease
tests/                межкомпонентные тесты
docs/                 архитектура и эксплуатация
```

## Разработка

```bash
# gateway
cd src/gateway
python -m venv venv && ./venv/bin/pip install -r requirements.txt
./venv/bin/python -m pytest -q

# оркестратор (нужен PostgreSQL, см. src/orchestrator/.env.example)
cd src/orchestrator
python -m venv venv && ./venv/bin/pip install -r requirements.txt
./venv/bin/python -m pytest -q
```

CI прогоняет оба набора тестов на каждый push.

## Поддержка

Проект развивается на условиях **best effort**. Гарантий и сроков нет. Если
нужна доработка — форкайте и развивайте самостоятельно; pull request'ы
приветствуются. См. [CONTRIBUTING.md](CONTRIBUTING.md).

## Лицензия

[MIT](LICENSE). Используйте на свой страх и риск. Сторонние компоненты
сохраняют свои лицензии; см. [NOTICE](NOTICE).
