#!/bin/bash
# Helper script to run Gateway in the correct way

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "🚀 Starting Herdr Gateway..."
echo "   Project root: $PROJECT_ROOT"
echo ""

# Activate venv
if [ ! -d "$SCRIPT_DIR/venv" ]; then
    echo "❌ Virtual environment not found at $SCRIPT_DIR/venv"
    echo "   Please run: python3 -m venv venv && source venv/bin/activate && pip install -e ."
    exit 1
fi

source "$SCRIPT_DIR/venv/bin/activate"

# Check config
CONFIG_FILE="$HOME/.config/herdr-gateway/config.yaml"
if [ ! -f "$CONFIG_FILE" ]; then
    echo "⚠️  Config file not found at $CONFIG_FILE"
    echo "   Gateway will try to use defaults, but might fail."
    echo ""
fi

# Check token file
TOKEN_FILE="$HOME/.config/herdr-gateway/telegram-bot.token"
if [ ! -f "$TOKEN_FILE" ]; then
    echo "⚠️  Token file not found at $TOKEN_FILE"
    echo "   Please create it with your bot token."
    echo ""
fi

# Check orchestrator
echo "🔍 Checking orchestrator connection..."
ORCHESTRATOR_URL="${ORCHESTRATOR_URL:-http://localhost:8000}"
if curl -s -f "$ORCHESTRATOR_URL/health" >/dev/null 2>&1; then
    echo "✅ Orchestrator is reachable at $ORCHESTRATOR_URL"
else
    echo "⚠️  Orchestrator is NOT reachable at $ORCHESTRATOR_URL"
    echo "   Gateway will start but some features won't work."
    echo "   Make sure orchestrator is running before testing."
fi

echo ""
echo "📡 Starting in polling mode (webhook.enabled=false in config)..."
echo "   Press Ctrl+C to stop"
echo ""

cd "$PROJECT_ROOT"
exec python -m gateway.main
