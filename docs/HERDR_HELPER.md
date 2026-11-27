# Herdr helper

Каждая рабочая машина запускает небольшой HTTP-helper:

- bind: Tailscale IPv4, порт `49375`;
- token: `~/.config/herdr-helper/token` (mode `600`);
- systemd: `herdr-helper.service` (user unit, enabled);
- код: `src/machine_helper/app.py`.

Helper вызывается только оркестратором. Он умеет:

- `GET /panes` — живые Herdr panes (workspace/tab/pane, title, cwd, agent,
  status, agent session id);
- `POST /panes/open` — создать workspace/pane и запустить
  `opencode --session <runtime_id> <cwd>`;
- `POST /panes/<id>/agent/start` — запустить/возобновить OpenCode с известным
  `runtime_session_id` в уже восстановленной pane; используется recovery-job;
- `POST /panes/<id>/send` — отправить prompt/текст;
- `GET /panes/<id>/output` — прочитать вывод;
- `POST /panes/<id>/close` — закрыть pane/workspace;
- `POST /fs/ensure-dir` — создать рабочий каталог;
- `POST /git/status` — branch/HEAD/dirty/remote для рабочей директории;
- `POST /git/sync` — выровнять checkout на целевой машине: `git fetch origin`
  и `reset --hard <commit>`. Сбрасывает только если рабочее дерево **точно**
  совпадает с деревом коммита и у цели нет локальных коммитов; иначе 409.
  Если коммита нет в `origin`, helper добирает его по SSH с исходной машины
  (`fetch_url`); нужен SSH-доступ target→source.

## Поведение Herdr

- Новая logical session автоматически получает pane на машине-владельце.
- После reboot Herdr восстанавливает pane как обычные shell. Recovery-job
  оркестратора раз в 30 секунд проверяет активные сессии с pane binding и
  запускает в них `opencode --session <runtime_id>`; здоровые pane с нужной
  сессией и занятые другой сессией не трогаются. Если pane/workspace не
  восстановилась, job только логирует это и не создаёт дубликат.
- `herdr_pane_id`, `herdr_workspace_id`, `herdr_machine_id` хранятся в
  `logical_sessions`.
- При transfer старый pane закрывается, на target создаётся новый pane с
  импортированным runtime ID.
- При архивации сессии pane закрывается.
- Существующие panes, не привязанные к logical session, видны в Telegram:
  **Herdr panes → машина → pane**.
- Для pane можно посмотреть вывод и отправить текст; это one-shot, не
  полноценный chat mode.

## Установка/диагностика

```bash
# token
mkdir -p ~/.config/herdr-helper
openssl rand -hex 24 > ~/.config/herdr-helper/token
chmod 600 ~/.config/herdr-helper/token

# unit
systemctl --user daemon-reload
systemctl --user enable --now herdr-helper.service
systemctl --user status herdr-helper.service

# health
curl -H "Authorization: Bearer $(cat ~/.config/herdr-helper/token)" \
  http://$(tailscale ip -4):49375/health
```

Регистрация в оркестраторе:

```text
PUT /api/v1/machines/{id}/helper
{"api_url": "http://100.x.y.z:49375", "token": "..."}
```

## Ограничения

- Pane — терминал; его вывод не структурирован как сообщения OpenCode.
- Для logical session chat mode идёт через OpenCode API, pane просто отражает
  ту же сессию.
- Если helper недоступен, logical session продолжает работать headless;
  создание pane/папки будет пропущено или вернёт ошибку.
