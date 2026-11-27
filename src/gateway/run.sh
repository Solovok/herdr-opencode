#!/bin/bash
cd "$(dirname "$0")/.."
source gateway/venv/bin/activate
export PYTHONPATH="$(pwd):$PYTHONPATH"
exec uvicorn gateway.bot:app --host 127.0.0.1 --port 8443 --log-level info
