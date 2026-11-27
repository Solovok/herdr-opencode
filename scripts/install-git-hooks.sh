#!/usr/bin/env bash
# Install a native Git pre-commit hook that runs the secret scanner.
# No external dependencies and no GitHub Actions required.
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel)"
HOOK="$ROOT/.git/hooks/pre-commit"

cat > "$HOOK" <<'HOOK'
#!/usr/bin/env bash
set -euo pipefail
exec "$(git rev-parse --show-toplevel)/scripts/check-secrets.sh"
HOOK

chmod +x "$HOOK"
echo "Installed $HOOK"
echo "It will run scripts/check-secrets.sh before each commit."
