#!/bin/bash
# Тест ошибок OpenCode

export PATH=/home/user/.opencode/bin:$PATH

echo "=== Тест 1: Неверный API ключ ==="
ANTHROPIC_AUTH_TOKEN="invalid_token_test" \
ANTHROPIC_BASE_URL="https://api.tkbk.online/claude" \
ANTHROPIC_MODEL="claude-sonnet-5-5" \
cd ~/Projects/opencode-test && timeout 30 opencode --standalone --prompt "test" 2>&1 | head -50

echo ""
echo "=== Тест 2: Недоступный URL ==="
ANTHROPIC_AUTH_TOKEN="test" \
ANTHROPIC_BASE_URL="https://non-existent-api.example.com" \
ANTHROPIC_MODEL="claude-sonnet-5-5" \
cd ~/Projects/opencode-test && timeout 30 opencode --standalone --prompt "test" 2>&1 | head -50

echo ""
echo "=== Тест 3: Неверная модель ==="
source ~/.claude-test-api
ANTHROPIC_MODEL="nonexistent-model" \
cd ~/Projects/opencode-test && timeout 30 opencode --standalone --prompt "test" 2>&1 | head -50
