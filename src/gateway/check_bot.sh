#!/bin/bash
# Quick bot health check script

set -e

TOKEN_FILE="$HOME/.config/herdr-gateway/telegram-bot.token"

if [ ! -f "$TOKEN_FILE" ]; then
    echo "❌ Token file not found: $TOKEN_FILE"
    exit 1
fi

BOT_TOKEN=$(cat "$TOKEN_FILE")

echo "🤖 Telegram Bot Health Check"
echo "================================"
echo ""

echo "📋 Bot Info:"
curl -s "https://api.telegram.org/bot${BOT_TOKEN}/getMe" | jq -r '
  if .ok then
    "✅ Bot: @" + .result.username + " (" + .result.first_name + ")"
  else
    "❌ Error: " + .description
  end
'

echo ""
echo "🔗 Webhook Status:"
curl -s "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo" | jq -r '
  if .ok then
    if .result.url == "" then
      "✅ Webhook: NOT SET (polling mode active)\n" +
      "   Pending updates: " + (.result.pending_update_count | tostring)
    else
      "⚠️  Webhook: " + .result.url + "\n" +
      "   Last error: " + (.result.last_error_message // "none") + "\n" +
      "   Pending updates: " + (.result.pending_update_count | tostring) + "\n" +
      "\n⚠️  For local testing, delete webhook with:\n" +
      "   curl -X POST \"https://api.telegram.org/bot${BOT_TOKEN}/deleteWebhook?drop_pending_updates=true\""
    end
  else
    "❌ Error: " + .description
  end
'

echo ""
echo "🔍 Gateway Process:"
if pgrep -f "python.*gateway.main" > /dev/null; then
    PID=$(pgrep -f "python.*gateway.main")
    echo "✅ Gateway is running (PID: $PID)"
    echo ""
    echo "📊 Recent logs:"
    tail -5 ~/.local/share/herdr-gateway/gateway.log 2>/dev/null | jq -r '.event' || echo "   (log file not found or not JSON)"
else
    echo "❌ Gateway is NOT running"
    echo ""
    echo "   Start with: ./run_gateway.sh"
fi

echo ""
echo "🔌 Orchestrator:"
ORCHESTRATOR_URL="${ORCHESTRATOR_URL:-http://localhost:8000}"
if curl -s -f "$ORCHESTRATOR_URL/health" >/dev/null 2>&1; then
    VERSION=$(curl -s "$ORCHESTRATOR_URL/health" | jq -r '.version // "unknown"')
    echo "✅ Orchestrator is up at $ORCHESTRATOR_URL (version: $VERSION)"
else
    echo "❌ Orchestrator is NOT reachable at $ORCHESTRATOR_URL"
fi
