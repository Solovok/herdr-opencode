# Quick Start: Gateway

## 1. Orchestrator

Оркестратор работает как systemd user service (на рабочем десктопе):

```bash
./scripts/manage-orchestrator-service.sh install
./scripts/manage-orchestrator-service.sh enable
./scripts/manage-orchestrator-service.sh start
curl http://192.0.2.10:8000/api/v1/health
```

## 2. Gateway

```bash
./scripts/setup-gateway.sh --prod
# config: ~/.config/herdr-gateway/config.yaml
#   orchestrator.api_url: http://192.0.2.10:8000
#   telegram.webhook.enabled: true    # webhook через gateway.example.com
#   telegram.proxy: "http://127.0.0.1:3128"  # только для исходящих вызовов Bot API
./scripts/manage-gateway.sh install
./scripts/manage-gateway.sh enable
./scripts/manage-gateway.sh start
curl http://192.0.2.12:8443/health
```

Токен:

```bash
read -rsp "Bot token: " T
printf '%s' "$T" > ~/.config/herdr-gateway/telegram-bot.token
chmod 600 ~/.config/herdr-gateway/telegram-bot.token
```

## 3. Проверка

В Telegram: `/start`, `/sessions`, `/show <session>`, `/send <session> текст`,
`/complete <session>`. В настройках доступны подписки и часовой пояс; язык — RU
(EN в Phase 12).

Логи:

```bash
./scripts/manage-gateway.sh logs
journalctl --user -u orchestrator.service -f
```

## 4. OpenCode runtime на машине с агентом

```bash
# пользовательский сервис (Tailscale bridge)
cp scripts/opencode-bridge.user.service ~/.config/systemd/user/opencode-bridge.service
systemctl --user daemon-reload
systemctl --user enable --now opencode-bridge.service
loginctl enable-linger "$USER"

# сам сервер OpenCode (запускается при загрузке)
cp scripts/opencode-server.user.service ~/.config/systemd/user/opencode-server.service
systemctl --user enable opencode-server.service
```

Проверка с оркестратора:

```bash
curl -u "opencode:<password>" http://<worker-tailscale-ip>:49374/api/info
```

Пароль: `opencode service get` / `~/.config/opencode/service.json`.

## 5. Проверки перед изменениями

```bash
./scripts/check-secrets.sh
./scripts/install-git-hooks.sh
cd src/orchestrator && ./venv/bin/python -m pytest tests -q
cd src/gateway && ./venv/bin/python -m pytest tests -q
```
