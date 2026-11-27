#!/bin/bash
# Проверка целостности артефактов
# Usage: verify-artifacts.sh <project-id>

set -e

PROJECT_ID="$1"
SHARED_ROOT="${SHARED_ROOT:-$HOME/Projects/SharedArtifacts}"

if [ -z "$PROJECT_ID" ]; then
    echo "Usage: $0 <project-id>"
    exit 1
fi

LATEST_DIR="$SHARED_ROOT/$PROJECT_ID/latest"

if [ ! -d "$LATEST_DIR" ]; then
    echo "Error: artifacts not found: $LATEST_DIR"
    exit 1
fi

if [ ! -f "$LATEST_DIR/manifest.sha256" ]; then
    echo "Error: manifest.sha256 not found"
    exit 1
fi

echo "Verifying artifacts for $PROJECT_ID..."
cd "$LATEST_DIR"

if sha256sum -c manifest.sha256 --quiet; then
    echo "OK: All checksums match"

    if [ -f build-info.txt ]; then
        echo ""
        echo "Build info:"
        cat build-info.txt
    fi

    exit 0
else
    echo "ERROR: Checksum mismatch detected"
    exit 1
fi
