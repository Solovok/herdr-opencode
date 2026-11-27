#!/bin/bash
#
# Manage Herdr Gateway service
#
# Usage:
#   ./manage-gateway.sh <command>
#
# Commands:
#   start, stop, restart, status, logs, enable, disable, install, uninstall
#

set -e

COMMAND="${1:-status}"
SERVICE_NAME="herdr-gateway"

case "$COMMAND" in
    start)
        echo "Starting $SERVICE_NAME..."
        sudo systemctl start "$SERVICE_NAME"
        echo "✅ Service started"
        ;;

    stop)
        echo "Stopping $SERVICE_NAME..."
        sudo systemctl stop "$SERVICE_NAME"
        echo "✅ Service stopped"
        ;;

    restart)
        echo "Restarting $SERVICE_NAME..."
        sudo systemctl restart "$SERVICE_NAME"
        echo "✅ Service restarted"
        ;;

    status)
        sudo systemctl status "$SERVICE_NAME"
        ;;

    logs)
        sudo journalctl -u "$SERVICE_NAME" -f
        ;;

    enable)
        echo "Enabling $SERVICE_NAME (autostart on boot)..."
        sudo systemctl enable "$SERVICE_NAME"
        echo "✅ Service enabled"
        ;;

    disable)
        echo "Disabling $SERVICE_NAME..."
        sudo systemctl disable "$SERVICE_NAME"
        echo "✅ Service disabled"
        ;;

    install)
        echo "Installing $SERVICE_NAME..."
        ./setup-gateway.sh --prod
        ;;

    uninstall)
        echo "Uninstalling $SERVICE_NAME..."
        sudo systemctl stop "$SERVICE_NAME" 2>/dev/null || true
        sudo systemctl disable "$SERVICE_NAME" 2>/dev/null || true
        sudo rm -f "/etc/systemd/system/$SERVICE_NAME.service"
        sudo systemctl daemon-reload
        echo "✅ Service uninstalled"
        ;;

    *)
        echo "Unknown command: $COMMAND"
        echo ""
        echo "Usage: $0 <command>"
        echo ""
        echo "Commands:"
        echo "  start       - Start service"
        echo "  stop        - Stop service"
        echo "  restart     - Restart service"
        echo "  status      - Show service status"
        echo "  logs        - Follow service logs"
        echo "  enable      - Enable autostart on boot"
        echo "  disable     - Disable autostart"
        echo "  install     - Install service (runs setup-gateway.sh --prod)"
        echo "  uninstall   - Uninstall service"
        exit 1
        ;;
esac
