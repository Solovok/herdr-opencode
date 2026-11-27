#!/bin/bash
# Скрипт восстановления Herdr сессий после reboot
# Использование: ./scripts/restore-herdr-session.sh [--auto]

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

HERDR_DIR="$HOME/.config/herdr"
SESSION_FILE="$HERDR_DIR/session.json"
SNAPSHOTS_DIR="$HERDR_DIR/session-snapshots"

AUTO_MODE=false
if [ "$1" = "--auto" ]; then
    AUTO_MODE=true
fi

echo -e "${BLUE}=== Herdr Session Recovery Tool ===${NC}\n"

# Проверка что Herdr установлен
if ! which herdr > /dev/null 2>&1; then
    echo -e "${RED}Error: herdr not found in PATH${NC}"
    exit 1
fi

# Проверка директорий
if [ ! -d "$SNAPSHOTS_DIR" ]; then
    echo -e "${RED}Error: Snapshots directory not found: $SNAPSHOTS_DIR${NC}"
    echo "No snapshots available for recovery."
    exit 1
fi

# Текущий session.json
if [ ! -f "$SESSION_FILE" ]; then
    echo -e "${YELLOW}Warning: session.json not found${NC}"
    CURRENT_SIZE=0
else
    CURRENT_SIZE=$(stat -f%z "$SESSION_FILE" 2>/dev/null || stat -c%s "$SESSION_FILE" 2>/dev/null)
    echo -e "Current session.json: ${BLUE}$CURRENT_SIZE bytes${NC}"
fi

# Найти snapshots
echo -e "\n${BLUE}Available snapshots:${NC}"
SNAPSHOTS=($(ls -t "$SNAPSHOTS_DIR"/session-*.json 2>/dev/null))

if [ ${#SNAPSHOTS[@]} -eq 0 ]; then
    echo -e "${RED}No snapshots found${NC}"
    exit 1
fi

# Показать snapshots
for i in "${!SNAPSHOTS[@]}"; do
    snapshot="${SNAPSHOTS[$i]}"
    size=$(stat -f%z "$snapshot" 2>/dev/null || stat -c%s "$snapshot" 2>/dev/null)
    date=$(stat -f "%Sm" -t "%Y-%m-%d %H:%M:%S" "$snapshot" 2>/dev/null || stat -c "%y" "$snapshot" 2>/dev/null | cut -d'.' -f1)

    echo -e "  [$i] ${GREEN}$(basename "$snapshot")${NC}"
    echo -e "      Size: $size bytes, Date: $date"

    # Показать краткое содержимое
    workspaces=$(cat "$snapshot" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('workspaces', [])))" 2>/dev/null || echo "?")
    echo -e "      Workspaces: $workspaces"
    echo
done

# Автоматический выбор: самый большой snapshot
if [ "$AUTO_MODE" = true ]; then
    LATEST_SNAPSHOT=""
    MAX_SIZE=0

    for snapshot in "${SNAPSHOTS[@]}"; do
        size=$(stat -f%z "$snapshot" 2>/dev/null || stat -c%s "$snapshot" 2>/dev/null)
        if [ $size -gt $MAX_SIZE ] && [ $size -gt 1000 ]; then
            MAX_SIZE=$size
            LATEST_SNAPSHOT="$snapshot"
        fi
    done

    if [ -z "$LATEST_SNAPSHOT" ]; then
        echo -e "${RED}No suitable snapshot found (all < 1KB)${NC}"
        exit 1
    fi

    if [ $MAX_SIZE -le $CURRENT_SIZE ]; then
        echo -e "${GREEN}Current session.json is already larger than snapshots${NC}"
        echo "Nothing to restore."
        exit 0
    fi

    echo -e "${GREEN}Auto-selected: $(basename "$LATEST_SNAPSHOT") ($MAX_SIZE bytes)${NC}"
    SELECTED_SNAPSHOT="$LATEST_SNAPSHOT"
else
    # Ручной выбор
    echo -e "${YELLOW}Which snapshot to restore?${NC} (0-$((${#SNAPSHOTS[@]}-1)) or 'q' to quit)"
    read -p "Selection: " selection

    if [ "$selection" = "q" ]; then
        echo "Cancelled."
        exit 0
    fi

    if ! [[ "$selection" =~ ^[0-9]+$ ]] || [ "$selection" -ge ${#SNAPSHOTS[@]} ]; then
        echo -e "${RED}Invalid selection${NC}"
        exit 1
    fi

    SELECTED_SNAPSHOT="${SNAPSHOTS[$selection]}"
fi

# Подтверждение
echo -e "\n${YELLOW}This will:${NC}"
echo "1. Stop Herdr server (if running)"
echo "2. Backup current session.json"
echo "3. Restore: $(basename "$SELECTED_SNAPSHOT")"
echo "4. Start Herdr"
echo

if [ "$AUTO_MODE" != true ]; then
    read -p "Continue? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Cancelled."
        exit 0
    fi
fi

# 1. Stop Herdr
echo -e "\n${BLUE}Stopping Herdr...${NC}"
herdr server stop 2>/dev/null || echo "Herdr was not running"

# 2. Backup current
if [ -f "$SESSION_FILE" ]; then
    BACKUP="$SESSION_FILE.backup-$(date +%Y%m%d-%H%M%S)"
    echo -e "${BLUE}Backing up current session.json...${NC}"
    cp "$SESSION_FILE" "$BACKUP"
    echo "Backup: $BACKUP"
fi

# 3. Restore
echo -e "${BLUE}Restoring snapshot...${NC}"
cp "$SELECTED_SNAPSHOT" "$SESSION_FILE"

# 4. Start Herdr (опционально)
echo -e "\n${GREEN}✓ Snapshot restored successfully${NC}"
echo -e "\nTo start Herdr with restored session, run:"
echo -e "  ${BLUE}herdr${NC}"
echo

# Показать что восстановлено
echo -e "${BLUE}Restored workspaces:${NC}"
python3 -c "
import json
with open('$SESSION_FILE') as f:
    data = json.load(f)
    for ws in data.get('workspaces', []):
        print(f\"  - {ws.get('id')}: {ws.get('identity_cwd', 'N/A')}\")
        print(f\"    Tabs: {len(ws.get('tabs', []))}, Panes: {len(ws.get('tabs', [{}])[0].get('panes', {}))}\")
" 2>/dev/null || echo "  (Could not parse workspace info)"

echo -e "\n${GREEN}Done!${NC}"
