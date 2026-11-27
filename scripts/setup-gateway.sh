#!/bin/bash
#
# Setup script for Herdr Telegram Gateway
#
# Usage:
#   ./setup-gateway.sh [--dev|--prod]
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
GATEWAY_SRC="$PROJECT_ROOT/src/gateway"

CONFIG_DIR="$HOME/.config/herdr-gateway"
DATA_DIR="$HOME/.local/share/herdr-gateway"
LOG_DIR="/var/log/herdr"

MODE="${1:-dev}"

echo "🚀 Herdr Telegram Gateway Setup"
echo "================================"
echo ""
echo "Mode: $MODE"
echo "Gateway source: $GATEWAY_SRC"
echo "Config dir: $CONFIG_DIR"
echo "Data dir: $DATA_DIR"
echo ""

# Check if gateway source exists
if [ ! -d "$GATEWAY_SRC" ]; then
    echo "❌ Gateway source not found: $GATEWAY_SRC"
    exit 1
fi

# Create directories
echo "📁 Creating directories..."
mkdir -p "$CONFIG_DIR"
mkdir -p "$DATA_DIR"

if [ "$MODE" = "prod" ]; then
    sudo mkdir -p "$LOG_DIR"
    sudo chown $USER:$USER "$LOG_DIR"
fi

# Setup Python virtual environment
echo ""
echo "🐍 Setting up Python virtual environment..."
cd "$GATEWAY_SRC"

if [ ! -d "venv" ]; then
    python3 -m venv venv
    echo "✅ Virtual environment created"
else
    echo "ℹ️  Virtual environment already exists"
fi

source venv/bin/activate

echo "📦 Installing dependencies..."
pip install --upgrade pip > /dev/null
pip install -r requirements.txt > /dev/null
echo "✅ Dependencies installed"

# Copy config template
echo ""
echo "⚙️  Setting up configuration..."

if [ ! -f "$CONFIG_DIR/config.yaml" ]; then
    cp "$GATEWAY_SRC/config.template.yaml" "$CONFIG_DIR/config.yaml"
    echo "✅ Config template copied to $CONFIG_DIR/config.yaml"

    # Adjust for mode
    if [ "$MODE" = "prod" ]; then
        # The orchestrator runs on another machine; require its URL explicitly.
        if [ -n "${ORCHESTRATOR_API_URL:-}" ]; then
            sed -i "s|http://localhost:8000|$ORCHESTRATOR_API_URL|" "$CONFIG_DIR/config.yaml"
        fi
        sed -i "0,/enabled: true/s//enabled: true/" "$CONFIG_DIR/config.yaml"
        echo "ℹ️  Config adjusted for production"
    else
        sed -i "0,/enabled: true/s//enabled: false/" "$CONFIG_DIR/config.yaml"
    fi
else
    echo "ℹ️  Config already exists: $CONFIG_DIR/config.yaml"
fi

# Setup bot token
if [ ! -f "$CONFIG_DIR/telegram-bot.token" ]; then
    echo ""
    echo "🔑 Bot token not found"
    read -p "Enter Telegram bot token (from @BotFather): " BOT_TOKEN

    if [ -n "$BOT_TOKEN" ]; then
        echo "$BOT_TOKEN" > "$CONFIG_DIR/telegram-bot.token"
        chmod 600 "$CONFIG_DIR/telegram-bot.token"
        echo "✅ Bot token saved to $CONFIG_DIR/telegram-bot.token"
    else
        echo "⚠️  No token provided. You'll need to create it manually."
    fi
else
    echo "ℹ️  Bot token already exists"
fi

# Test components
echo ""
echo "🧪 Testing components..."
cd "$GATEWAY_SRC"
source venv/bin/activate

if python test_components.py > /tmp/gateway-test.log 2>&1; then
    echo "✅ Component tests passed"
else
    echo "⚠️  Component tests failed. Check /tmp/gateway-test.log"
    echo "   This is OK if Orchestrator is not running yet."
fi

# Setup systemd service (prod only)
if [ "$MODE" = "prod" ]; then
    echo ""
    echo "🔧 Setting up systemd service..."

    SERVICE_FILE="/etc/systemd/system/herdr-gateway.service"

    if [ -f "$SERVICE_FILE" ]; then
        echo "ℹ️  Service already exists: $SERVICE_FILE"
        read -p "Overwrite? (y/N): " CONFIRM
        if [ "$CONFIRM" != "y" ]; then
            echo "Skipping service setup"
        fi
    fi

    if [ "$CONFIRM" = "y" ] || [ ! -f "$SERVICE_FILE" ]; then
        sudo tee "$SERVICE_FILE" > /dev/null <<EOF
[Unit]
Description=Herdr Telegram Gateway
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$PROJECT_ROOT/src
Environment="PYTHONPATH=$PROJECT_ROOT/src"
ExecStart=$GATEWAY_SRC/venv/bin/python -m gateway.main
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

        sudo systemctl daemon-reload
        echo "✅ Systemd service created"

        read -p "Enable and start service now? (y/N): " START_NOW
        if [ "$START_NOW" = "y" ]; then
            sudo systemctl enable herdr-gateway
            sudo systemctl start herdr-gateway
            echo "✅ Service started"
            echo ""
            echo "Check status:"
            echo "  sudo systemctl status herdr-gateway"
            echo "  sudo journalctl -u herdr-gateway -f"
        fi
    fi
fi

# Final instructions
echo ""
echo "✅ Setup complete!"
echo ""
echo "📝 Next steps:"
echo ""

if [ "$MODE" = "dev" ]; then
    echo "1. Edit config: $CONFIG_DIR/config.yaml"
    echo "   - Check whitelist_user_ids"
    echo "   - Verify orchestrator.api_url"
    echo ""
    echo "2. Start Orchestrator (in another terminal):"
    echo "   cd $PROJECT_ROOT/src/orchestrator"
    echo "   ./scripts/start-orchestrator.sh"
    echo ""
    echo "3. Start Gateway:"
    echo "   cd $GATEWAY_SRC"
    echo "   source venv/bin/activate"
    echo "   python -m gateway.main"
    echo ""
    echo "4. Test bot in Telegram:"
    echo "   Find your bot and send /start"
else
    echo "1. Verify config: $CONFIG_DIR/config.yaml"
    echo "   - webhook.url should be https://gateway.example.com/telegram-webhook"
    echo "   - orchestrator.api_url should be Tailscale IP"
    echo ""
    echo "2. Setup nginx (if not done yet):"
    echo "   See doc/work/phase_10/nginx/gateway.example.com.conf"
    echo ""
    echo "3. Start service:"
    echo "   sudo systemctl start herdr-gateway"
    echo "   sudo systemctl enable herdr-gateway"
    echo ""
    echo "4. Check logs:"
    echo "   sudo journalctl -u herdr-gateway -f"
fi

echo ""
echo "📚 Documentation:"
echo "   $GATEWAY_SRC/README.md"
echo "   $PROJECT_ROOT/doc/work/phase_10/implementation_plan.md"
