# OpenCode plugins

These plugins are installed into `~/.config/opencode/plugins` by
`scripts/install-opencode-plugins.sh`.

| Plugin | Purpose |
|---|---|
| `tmp-guard` | Keeps `rm` inside `/tmp/opencode` safe: rewrites relative paths when the shell sits in the scratch root, and blocks deletion through symlinks that lead outside. |
| `herdr-files` | Adds the `send_document(path, caption)` tool: validates the file against the session working directory and uploads it to the orchestrator, which delivers it to the Telegram topic. |

`herdr-files` reads the orchestrator URL from `HERDR_ORCHESTRATOR_URL`
(default `http://127.0.0.1:8000`). Workers must point it at the control node's
Tailscale address.
