#!/bin/bash
# Скрипт проверки окружения для Фазы 1: Herdr между машинами
# Использование: ./scripts/check-phase1-env.sh

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

PASSED=0
FAILED=0
WARNINGS=0

echo -e "${BLUE}=== Проверка окружения для Фазы 1: Herdr ===${NC}\n"

# Функция проверки
check() {
    local name="$1"
    local command="$2"
    local required="${3:-true}"

    echo -n "Проверка $name... "

    if eval "$command" > /dev/null 2>&1; then
        echo -e "${GREEN}✓${NC}"
        ((PASSED++))
        return 0
    else
        if [ "$required" = "true" ]; then
            echo -e "${RED}✗ (требуется)${NC}"
            ((FAILED++))
        else
            echo -e "${YELLOW}⚠ (рекомендуется)${NC}"
            ((WARNINGS++))
        fi
        return 1
    fi
}

# Функция получения версии
get_version() {
    local name="$1"
    local command="$2"

    echo -n "  Версия $name: "
    version=$(eval "$command" 2>&1 || echo "не определена")
    echo -e "${BLUE}$version${NC}"
}

echo -e "${BLUE}--- Основные инструменты ---${NC}"

# Git
check "Git" "which git"
if [ $? -eq 0 ]; then
    get_version "Git" "git --version | head -n1"
fi

# SSH
check "SSH" "which ssh"
if [ $? -eq 0 ]; then
    get_version "SSH" "ssh -V 2>&1 | head -n1"
fi

# Herdr
check "Herdr" "which herdr"
if [ $? -eq 0 ]; then
    get_version "Herdr" "herdr --version 2>&1 | head -n1"
else
    echo -e "${YELLOW}  Herdr не установлен. Установите перед началом Фазы 1.${NC}"
fi

# Tailscale
echo -e "\n${BLUE}--- Tailscale ---${NC}"
check "Tailscale" "which tailscale"
if [ $? -eq 0 ]; then
    get_version "Tailscale" "tailscale version | head -n1"

    echo -n "  Статус Tailscale: "
    if tailscale status > /dev/null 2>&1; then
        echo -e "${GREEN}подключен${NC}"
        echo -e "\n${BLUE}Список узлов Tailscale:${NC}"
        tailscale status | head -n 10
    else
        echo -e "${RED}не подключен${NC}"
        ((FAILED++))
    fi
fi

# SSH ключи
echo -e "\n${BLUE}--- SSH ключи ---${NC}"
if [ -f "$HOME/.ssh/id_ed25519.pub" ]; then
    echo -e "${GREEN}✓${NC} ED25519 ключ найден"
    ((PASSED++))
elif [ -f "$HOME/.ssh/id_rsa.pub" ]; then
    echo -e "${GREEN}✓${NC} RSA ключ найден"
    ((PASSED++))
else
    echo -e "${YELLOW}⚠${NC} SSH ключ не найден. Сгенерируйте:"
    echo "  ssh-keygen -t ed25519 -C \"herdr@\$(hostname)\""
    ((WARNINGS++))
fi

# Python (для будущих фаз)
echo -e "\n${BLUE}--- Python (для последующих фаз) ---${NC}"
check "Python 3" "which python3" false
if [ $? -eq 0 ]; then
    get_version "Python" "python3 --version"

    # Проверка версии Python >= 3.11
    py_version=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
    py_major=$(echo $py_version | cut -d. -f1)
    py_minor=$(echo $py_version | cut -d. -f2)

    if [ "$py_major" -ge 3 ] && [ "$py_minor" -ge 11 ]; then
        echo -e "  ${GREEN}✓${NC} Python >= 3.11"
    else
        echo -e "  ${YELLOW}⚠${NC} Python $py_version < 3.11 (рекомендуется 3.11+)"
    fi
fi

# pip
check "pip3" "which pip3" false

# PostgreSQL (для будущих фаз)
echo -e "\n${BLUE}--- PostgreSQL (для последующих фаз) ---${NC}"
check "psql" "which psql" false
if [ $? -eq 0 ]; then
    get_version "PostgreSQL" "psql --version"
fi

# Текущая машина
echo -e "\n${BLUE}--- Текущая машина ---${NC}"
echo "  Hostname: $(hostname)"
echo "  OS: $(uname -s)"
echo "  Kernel: $(uname -r)"
echo "  Arch: $(uname -m)"
echo "  User: $(whoami)"
echo "  Home: $HOME"
echo "  PWD: $(pwd)"

# Сетевые интерфейсы
echo -e "\n${BLUE}--- Сеть ---${NC}"
if which ip > /dev/null 2>&1; then
    echo "IP адреса:"
    ip -br addr show | grep -v "^lo" | while read line; do
        echo "  $line"
    done
fi

# Итоги
echo -e "\n${BLUE}=== Итоги ===${NC}"
echo -e "Проверок пройдено: ${GREEN}$PASSED${NC}"
echo -e "Проверок провалено: ${RED}$FAILED${NC}"
echo -e "Предупреждений: ${YELLOW}$WARNINGS${NC}"

if [ $FAILED -eq 0 ]; then
    echo -e "\n${GREEN}✓ Окружение готово для Фазы 1${NC}"
    echo -e "\nСледующие шаги:"
    echo "1. Проверьте phase1-herdr-runbook.md"
    echo "2. Убедитесь что Herdr установлен на всех машинах"
    echo "3. Настройте SSH ключи между машинами"
    echo "4. Следуйте чек-листу в runbook"
    exit 0
else
    echo -e "\n${RED}✗ Требуется установка недостающих компонентов${NC}"
    echo -e "\nУстраните ошибки перед началом Фазы 1"
    exit 1
fi
