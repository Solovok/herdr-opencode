#!/bin/bash
# Manage orchestrator systemd service

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SERVICE_FILE="$PROJECT_ROOT/src/orchestrator/orchestrator.service"
SYSTEMD_DIR="$HOME/.config/systemd/user"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

usage() {
    cat << EOF
Usage: $0 <command>

Commands:
    install     Install systemd service (user mode)
    uninstall   Remove systemd service
    start       Start orchestrator
    stop        Stop orchestrator
    restart     Restart orchestrator
    status      Show service status
    logs        Show service logs (follow)
    enable      Enable autostart on boot
    disable     Disable autostart on boot

Examples:
    $0 install
    $0 start
    $0 logs
EOF
}

check_service_file() {
    if [ ! -f "$SERVICE_FILE" ]; then
        echo -e "${RED}Error: Service file not found: $SERVICE_FILE${NC}"
        exit 1
    fi
}

install_service() {
    echo "Installing orchestrator systemd service..."

    check_service_file

    # Check prerequisites
    if [ ! -f "$PROJECT_ROOT/src/orchestrator/.env" ]; then
        echo -e "${RED}Error: .env file not found${NC}"
        echo "Run: cd src/orchestrator && cp .env.example .env"
        exit 1
    fi

    if [ ! -d "$PROJECT_ROOT/src/orchestrator/venv" ]; then
        echo -e "${RED}Error: Virtual environment not found${NC}"
        echo "Run: ./scripts/start-orchestrator.sh (it will create venv)"
        exit 1
    fi

    # Create user systemd directory
    mkdir -p "$SYSTEMD_DIR"

    # Render the template with the actual project location
    sed "s|__PROJECT_ROOT__|$PROJECT_ROOT|g" "$SERVICE_FILE" > "$SYSTEMD_DIR/orchestrator.service"

    # Check if PostgreSQL is managed by systemd
    if ! systemctl list-unit-files | grep -q "^postgresql.service"; then
        echo -e "${YELLOW}Note: PostgreSQL is not a systemd service${NC}"
    fi

    # Reload systemd
    systemctl --user daemon-reload

    echo -e "${GREEN}✅ Service installed${NC}"
    echo ""
    echo "Next steps:"
    echo "  $0 start          # Start service"
    echo "  $0 enable         # Enable autostart on boot"
    echo "  $0 status         # Check status"
}

uninstall_service() {
    echo "Uninstalling orchestrator systemd service..."

    # Stop and disable if running
    systemctl --user stop orchestrator.service 2>/dev/null || true
    systemctl --user disable orchestrator.service 2>/dev/null || true

    # Remove service file
    rm -f "$SYSTEMD_DIR/orchestrator.service"

    # Reload systemd
    systemctl --user daemon-reload

    echo -e "${GREEN}✅ Service uninstalled${NC}"
}

start_service() {
    echo "Starting orchestrator..."
    systemctl --user start orchestrator.service
    sleep 2
    systemctl --user status orchestrator.service --no-pager
    echo ""
    echo -e "${GREEN}✅ Service started${NC}"
    echo "Check logs: $0 logs"
}

stop_service() {
    echo "Stopping orchestrator..."
    systemctl --user stop orchestrator.service
    echo -e "${GREEN}✅ Service stopped${NC}"
}

restart_service() {
    echo "Restarting orchestrator..."
    systemctl --user restart orchestrator.service
    sleep 2
    systemctl --user status orchestrator.service --no-pager
    echo ""
    echo -e "${GREEN}✅ Service restarted${NC}"
}

status_service() {
    systemctl --user status orchestrator.service --no-pager
}

logs_service() {
    echo "Showing logs (Ctrl+C to exit)..."
    journalctl --user -u orchestrator.service -f
}

enable_service() {
    echo "Enabling autostart..."
    systemctl --user enable orchestrator.service

    # Enable lingering so service starts without user login
    loginctl enable-linger "$USER"

    echo -e "${GREEN}✅ Autostart enabled${NC}"
    echo "Service will start automatically on boot"
}

disable_service() {
    echo "Disabling autostart..."
    systemctl --user disable orchestrator.service
    echo -e "${GREEN}✅ Autostart disabled${NC}"
}

# Main
if [ $# -eq 0 ]; then
    usage
    exit 1
fi

case "$1" in
    install)
        install_service
        ;;
    uninstall)
        uninstall_service
        ;;
    start)
        start_service
        ;;
    stop)
        stop_service
        ;;
    restart)
        restart_service
        ;;
    status)
        status_service
        ;;
    logs)
        logs_service
        ;;
    enable)
        enable_service
        ;;
    disable)
        disable_service
        ;;
    *)
        echo -e "${RED}Unknown command: $1${NC}"
        echo ""
        usage
        exit 1
        ;;
esac
