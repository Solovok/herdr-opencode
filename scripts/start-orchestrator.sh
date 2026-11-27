#!/bin/bash
# Start the orchestrator service

set -euo pipefail

# Get script directory and navigate to orchestrator
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ORCHESTRATOR_DIR="$PROJECT_ROOT/src/orchestrator"

cd "$ORCHESTRATOR_DIR"

# Check if .env exists
if [ ! -f .env ]; then
    echo "Error: .env file not found in $ORCHESTRATOR_DIR"
    echo "Copy .env.example to .env and configure it first:"
    echo "  cd $ORCHESTRATOR_DIR"
    echo "  cp .env.example .env"
    echo "  nano .env"
    exit 1
fi

# Check if virtual environment exists
if [ ! -d venv ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# Activate venv
source venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -q -r requirements.txt

# Run migrations
echo "Running database migrations..."
alembic upgrade head

# Start server
echo "Starting orchestrator on http://localhost:8000"
echo "API docs: http://localhost:8000/docs"
echo "Press Ctrl+C to stop"
echo ""
python -m app.main
