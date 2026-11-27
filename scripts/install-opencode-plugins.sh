#!/usr/bin/env bash
# Install the OpenCode plugins shipped with herdr-opencode.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/plugins/opencode"
DEST="${OPENCODE_CONFIG_DIR:-$HOME/.config/opencode}/plugins"

if [[ ! -d "$SRC" ]]; then
  echo "Plugin sources not found at $SRC" >&2
  exit 1
fi

mkdir -p "$DEST"
for plugin in tmp-guard herdr-files; do
  rm -rf "$DEST/$plugin"
  cp -a "$SRC/$plugin" "$DEST/$plugin"
  echo "installed $plugin -> $DEST/$plugin"
done

cat <<'EOF'

Set the orchestrator URL for the OpenCode service (default is localhost):

  # control node
  opencode service set env HERDR_ORCHESTRATOR_URL http://127.0.0.1:8000

  # worker (use the control node's Tailscale IP)
  opencode service set env HERDR_ORCHESTRATOR_URL http://<tailscale-ip>:8000

Then reload OpenCode (config changes are watched; plugin source changes may need
`opencode service restart`).
EOF
