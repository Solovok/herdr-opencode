#!/bin/bash
# Публикация артефактов в SharedArtifacts
# Usage: publish-artifacts.sh <project-id> <artifact-dir>

set -e

PROJECT_ID="$1"
ARTIFACT_DIR="$2"
SHARED_ROOT="${SHARED_ROOT:-$HOME/Projects/SharedArtifacts}"

if [ -z "$PROJECT_ID" ] || [ -z "$ARTIFACT_DIR" ]; then
    echo "Usage: $0 <project-id> <artifact-dir>"
    echo "Example: $0 herdr-opencode ./build"
    exit 1
fi

if [ ! -d "$ARTIFACT_DIR" ]; then
    echo "Error: artifact directory does not exist: $ARTIFACT_DIR"
    exit 1
fi

# Git информация
GIT_SHA=$(git rev-parse HEAD 2>/dev/null || echo "unknown")
GIT_DIRTY=$(git diff --quiet 2>/dev/null || echo "-dirty")
GIT_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")

# Целевые директории
LATEST_DIR="$SHARED_ROOT/$PROJECT_ID/latest"
HISTORY_DIR="$SHARED_ROOT/$PROJECT_ID/history/$(date +%Y%m%d-%H%M%S)-${GIT_SHA:0:8}"

# Создать структуру
mkdir -p "$LATEST_DIR" "$HISTORY_DIR"

# Копировать артефакты
echo "Publishing artifacts for $PROJECT_ID..."
echo "Source: $ARTIFACT_DIR"
echo "Target: $LATEST_DIR"

rsync -av --delete "$ARTIFACT_DIR/" "$LATEST_DIR/"
rsync -av "$ARTIFACT_DIR/" "$HISTORY_DIR/"

# Создать build-info.txt
cat > "$LATEST_DIR/build-info.txt" << EOF
project_id: $PROJECT_ID
git_commit: ${GIT_SHA}${GIT_DIRTY}
git_branch: $GIT_BRANCH
build_date: $(date -u +%Y-%m-%dT%H:%M:%SZ)
build_host: $(hostname)
EOF

cp "$LATEST_DIR/build-info.txt" "$HISTORY_DIR/build-info.txt"

# Создать manifest.sha256
echo "Generating SHA-256 manifest..."
(cd "$LATEST_DIR" && find . -type f ! -name 'manifest.sha256' -exec sha256sum {} \; | sort > manifest.sha256)
cp "$LATEST_DIR/manifest.sha256" "$HISTORY_DIR/manifest.sha256"

echo "Published:"
echo "  Latest: $LATEST_DIR"
echo "  History: $HISTORY_DIR"
echo "  Commit: ${GIT_SHA}${GIT_DIRTY}"
