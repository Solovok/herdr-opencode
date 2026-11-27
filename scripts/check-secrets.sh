#!/usr/bin/env bash
# Fail if staged changes contain something that looks like a real credential.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

# Patterns deliberately narrow: obviously fake test values are filtered below.
PATTERNS='([0-9]{8,10}:[A-Za-z0-9_-]{35}|sk-[A-Za-z0-9]{32,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN (RSA|OPENSSH|EC|PGP) PRIVATE KEY-----)'
ALLOWLIST='FAKE|fake|example|placeholder|YOUR_|\*\*\*'

matches=$(git grep --cached -nEI "$PATTERNS" -- . 2>/dev/null || true)
matches=$(printf '%s\n' "$matches" | grep -vE "$ALLOWLIST" || true)

if [ -n "$(printf '%s' "$matches" | tr -d '[:space:]')" ]; then
    printf '%s\n\n' "$matches"
    echo "ERROR: possible secret in staged files (see matches above)."
    echo "Remove the secret, rotate it, and store it outside the repository."
    exit 1
fi

echo "No secrets detected in staged changes."
