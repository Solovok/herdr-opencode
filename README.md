# herdr-opencode

**Telegram control plane and multi-machine orchestrator for OpenCode AI agents.**

`herdr-opencode` turns a set of machines running [Herdr](https://herdr.dev) and
[OpenCode](https://opencode.ai) into one workspace: sessions are imported from
terminal panes, controlled from Telegram forum topics, and can move between
machines. Each session keeps its own project folder, model, budget and history.

> 🇷🇺 [Русская версия](README.ru.md)

## What it does

- **Telegram as the remote control** — one forum topic per session: send text,
  voice or files, answer permission requests and agent questions, watch the
  answer stream live.
- **Multi-machine** — the control node talks to worker machines over Tailscale;
  Herdr runs the panes, OpenCode runs the agent.
- **Session transfer** — a session can be moved to another machine with a
  cooperative lease protocol, keeping history and the working tree.
- **Files both ways** — an owner sends a document into a topic; the agent reads
  it locally. The agent sends results back with `send_document`.
- **Budgets and usage** — per-provider/account/model budgets, usage tracking with
  explicit confidence levels.
- **Safety first** — permission rules, secret redaction, symlink-safe file
  handling, and a watchdog that recovers the Telegram connection.

## Architecture

```
        Telegram (forum topics, voice, files)
                       │
                ┌──────▼───────┐
                │   gateway    │  Telegram bot, topics, streaming, files
                └──────┬───────┘
                       │ HTTP (Tailscale)
                ┌──────▼───────┐
                │ orchestrator │  sessions, events, budgets, transfer
                └──────┬───────┘
             ┌─────────┴─────────┐
      ┌──────▼──────┐     ┌──────▼──────┐
      │  worker A   │     │  worker B   │
      │ Herdr +     │     │ Herdr +     │
      │ OpenCode +  │     │ OpenCode +  │
      │ helper      │     │ helper      │
      └─────────────┘     └─────────────┘
```

The **control node** runs the orchestrator and the gateway. Every **worker**
runs Herdr, OpenCode and the machine helper. All machines join one Tailscale
tailnet; the helper is reachable only over it.

## Requirements

| Component | Version |
|---|---|
| Herdr | ≥ 0.9.5 |
| OpenCode | V2 (≥ 2.2) |
| Python (orchestrator, helper) | 3.11+ |
| PostgreSQL | 16 |
| Docker + Compose (control node) | recent |
| Tailscale | on every machine |
| OS | Linux (control node and worker), macOS (worker) |

Herdr is a separate product: install it from <https://herdr.dev> (Homebrew
formula available). OpenCode is installed from <https://opencode.ai>.

## Status

**v0.1 is in progress.** The code is being prepared for a one-command install:

- [x] configuration layer and sanitised defaults
- [x] OpenCode plugins in the repository (`plugins/opencode/`)
- [ ] `docker compose` control node
- [ ] interactive installer and `doctor`
- [ ] worker installer (systemd / launchd)
- [ ] clean-room CI smoke test
- [ ] English and Russian quick start

Until the installer lands, the repository is a source distribution: read
[`docs/`](docs/) and the component READMEs. Expect breaking changes before
`v0.1.0`.

## Repository layout

```
src/orchestrator/     session orchestration API (FastAPI, PostgreSQL)
src/gateway/          Telegram gateway (python-telegram-bot, SQLite state)
src/machine_helper/   per-machine helper: panes, git, files
src/adapters/         OpenCode / provider adapters
plugins/opencode/     OpenCode plugins shipped with the project
scripts/              install and maintenance scripts
lib/                  shell helpers for session/lease tooling
tests/                cross-component tests
docs/                 architecture and operations guides
```

## Development

```bash
# gateway
cd src/gateway
python -m venv venv && ./venv/bin/pip install -r requirements.txt
./venv/bin/python -m pytest -q

# orchestrator (needs PostgreSQL, see src/orchestrator/.env.example)
cd src/orchestrator
python -m venv venv && ./venv/bin/pip install -r requirements.txt
./venv/bin/python -m pytest -q
```

CI runs the gateway suite and the orchestrator suite on every push.

## Support

This is a best-effort open-source project. There is **no SLA** and no promise of
timely fixes. If you need a change, fork the repository and develop it yourself;
pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). Use it at your own risk. Third-party components keep their own
licenses; see [NOTICE](NOTICE).
