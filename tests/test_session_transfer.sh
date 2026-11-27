#!/usr/bin/env bash
# Integration test for session transfer protocol

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
LIB_DIR="$PROJECT_ROOT/lib"

# Source test framework and dependencies
source "$SCRIPT_DIR/test_framework.sh"
source "$PROJECT_ROOT/scripts/session_transfer.sh"

# Test setup with bare repo
setup_test_env() {
    export TEST_SOURCE_DIR="/tmp/herdr-test-source-$$"
    export TEST_TARGET_DIR="/tmp/herdr-test-target-$$"
    export TEST_BARE_REPO="/tmp/herdr-test-bare-$$"

    # Create bare repo
    git init --bare "$TEST_BARE_REPO" 2>&1 | grep -v "подсказка:" >/dev/null || true

    # Initialize source
    git clone "$TEST_BARE_REPO" "$TEST_SOURCE_DIR" 2>&1 | grep -v "подсказка:" >/dev/null || true
    (cd "$TEST_SOURCE_DIR" && git config user.email "test@test.com" && git config user.name "Test")

    echo "test content" > "$TEST_SOURCE_DIR/test.txt"
    (cd "$TEST_SOURCE_DIR" && git add . && git commit -m "Initial") 2>&1 | grep -v "подсказка:" >/dev/null || true
    (cd "$TEST_SOURCE_DIR" && git push origin master) 2>&1 | grep -v "подсказка:" >/dev/null || true

    # Clone to target
    git clone "$TEST_BARE_REPO" "$TEST_TARGET_DIR" 2>&1 | grep -v "подсказка:" >/dev/null || true
    (cd "$TEST_TARGET_DIR" && git config user.email "test@test.com" && git config user.name "Test")
}

teardown_test_env() {
    rm -rf "$TEST_SOURCE_DIR" "$TEST_TARGET_DIR" "$TEST_BARE_REPO" 2>/dev/null || true
}

# === Tests ===

test_git_checkpoint() {
    test_start "git_checkpoint: creates commit"

    echo "new content" >> "$TEST_SOURCE_DIR/test.txt"
    local sha
    sha=$(git_checkpoint "$TEST_SOURCE_DIR" "Test checkpoint" 2>&1 | grep -v "подсказка:" | tail -1)

    assert_true "[[ -n '$sha' ]]" "Commit SHA should not be empty" && \
    assert_equals 40 ${#sha} "Commit SHA should be 40 chars" && \
    test_pass
}

test_git_status_summary() {
    test_start "git_status_summary: reports status"

    echo "modified" >> "$TEST_SOURCE_DIR/test.txt"
    local status
    status=$(git_status_summary "$TEST_SOURCE_DIR")

    local modified
    modified=$(echo "$status" | jq -r '.modified')

    assert_true "[[ $modified -gt 0 ]]" "Should detect modified files" && test_pass
}

test_target_validation_commit() {
    test_start "target_validation: verifies commit exists"

    local commit_sha
    commit_sha=$(git -C "$TEST_SOURCE_DIR" rev-parse HEAD)

    # Push to remote
    (cd "$TEST_SOURCE_DIR" && git push origin master) 2>&1 | grep -v "подсказка:" >/dev/null || true

    # Pull on target
    (cd "$TEST_TARGET_DIR" && git pull) 2>&1 | grep -v "подсказка:" >/dev/null || true

    # Validate on target
    local result
    result=$(validate_target "$TEST_TARGET_DIR" "$commit_sha" "[]" "{}")

    local is_valid
    is_valid=$(echo "$result" | jq -r '.valid')

    assert_equals "true" "$is_valid" "Target should be valid" && test_pass
}

test_transfer_prepare() {
    test_start "transfer_prepare: creates transfer ID"

    local session_id="test-xfer-$(date +%s)"
    session_create "$session_id" "test-project" "machine1" > /dev/null

    local transfer_id
    transfer_id=$(transfer_prepare "$session_id" "machine2" "test-user")

    assert_true "[[ -n '$transfer_id' ]]" "Transfer ID should not be empty" && test_pass
}

test_transfer_git_checkpoint() {
    test_start "transfer_git_checkpoint: creates checkpoint"

    local session_id="test-checkpoint-$(date +%s)"
    session_create "$session_id" "test-project" "machine1" > /dev/null
    transfer_prepare "$session_id" "machine2" "test-user" > /dev/null

    echo "change for checkpoint" >> "$TEST_SOURCE_DIR/test.txt"

    local commit_sha
    commit_sha=$(transfer_git_checkpoint "$session_id" "$TEST_SOURCE_DIR" 2>&1 | grep -v "подсказка:" | tail -1)

    assert_true "[[ -n '$commit_sha' ]]" "Checkpoint SHA should not be empty" && test_pass
}

# === Main ===

echo "=== Integration Tests: Session Transfer ===" >&2
echo "" >&2

setup_test_env

test_git_checkpoint
test_git_status_summary
test_target_validation_commit
test_transfer_prepare
test_transfer_git_checkpoint

teardown_test_env

test_summary
