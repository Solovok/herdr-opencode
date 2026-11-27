#!/usr/bin/env bash
# Tests for session_db, lease_manager, and audit_log

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Use temporary directory for tests
export SESSIONS_DIR="$(mktemp -d)/sessions"
export AUDIT_DIR="$(mktemp -d)/audit"
mkdir -p "$SESSIONS_DIR" "$AUDIT_DIR"

source "$PROJECT_ROOT/lib/session_db.sh"
source "$PROJECT_ROOT/lib/lease_manager.sh"
source "$PROJECT_ROOT/lib/audit_log.sh"

# Color output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

TESTS_RUN=0
TESTS_PASSED=0
TESTS_FAILED=0

test_start() {
    echo -e "${YELLOW}▶ $1${NC}"
    TESTS_RUN=$((TESTS_RUN + 1))
}

test_pass() {
    echo -e "${GREEN}✓ PASS${NC}"
    TESTS_PASSED=$((TESTS_PASSED + 1))
}

test_fail() {
    echo -e "${RED}✗ FAIL: $1${NC}"
    TESTS_FAILED=$((TESTS_FAILED + 1))
}

assert_equals() {
    local expected="$1"
    local actual="$2"
    local message="${3:-}"

    if [[ "$expected" == "$actual" ]]; then
        return 0
    else
        test_fail "$message: expected '$expected', got '$actual'"
        return 1
    fi
}

assert_true() {
    local condition="$1"
    local message="${2:-}"

    if eval "$condition"; then
        return 0
    else
        test_fail "$message: condition failed"
        return 1
    fi
}

cleanup() {
    rm -rf "$SESSIONS_DIR" "$AUDIT_DIR"
}

trap cleanup EXIT

# Test session_db.sh
test_session_create() {
    test_start "session_create: creates new session"

    local session_id="test-session-$(date +%s)"
    session_create "$session_id" "test-project" "test-machine" > /dev/null

    if [[ -f "$SESSIONS_DIR/${session_id}.json" ]]; then
        test_pass
    else
        test_fail "Session file not created"
    fi
}

test_session_get() {
    test_start "session_get: retrieves session data"

    local session_id="test-get-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    local data
    data=$(session_get "$session_id")

    local retrieved_id
    retrieved_id=$(echo "$data" | jq -r '.logical_session_id')

    assert_equals "$session_id" "$retrieved_id" "Session ID mismatch" && test_pass
}

test_session_update() {
    test_start "session_update: updates session fields"

    local session_id="test-update-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    session_update "$session_id" '{"status": "running", "test_field": "test_value"}'

    local status
    status=$(session_get_field "$session_id" "status")

    assert_equals "running" "$status" "Status not updated" && test_pass
}

test_session_list() {
    test_start "session_list: lists all sessions"

    local sid1="list-test-1-$(date +%s)"
    local sid2="list-test-2-$(date +%s)"

    session_create "$sid1" "proj1" "machine1" > /dev/null
    session_create "$sid2" "proj2" "machine2" > /dev/null

    local count
    count=$(session_list | jq 'length')

    assert_true "[[ $count -ge 2 ]]" "Expected at least 2 sessions" && test_pass
}

test_session_list_filter() {
    test_start "session_list: filters by status"

    local sid1="filter-test-1-$(date +%s)"
    local sid2="filter-test-2-$(date +%s)"

    session_create "$sid1" "proj1" "machine1" > /dev/null
    session_set_status "$sid1" "running"

    session_create "$sid2" "proj2" "machine2" > /dev/null
    session_set_status "$sid2" "paused"

    local count
    count=$(session_list --filter status=running | jq 'length')

    assert_true "[[ $count -ge 1 ]]" "Expected at least 1 running session" && test_pass
}

# Test lease_manager.sh
test_lease_validate() {
    test_start "lease_validate: validates correct epoch"

    local session_id="lease-val-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    if lease_validate "$session_id" 1 2>/dev/null; then
        test_pass
    else
        test_fail "Valid epoch rejected"
    fi
}

test_lease_validate_mismatch() {
    test_start "lease_validate: rejects incorrect epoch"

    local session_id="lease-mis-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    if lease_validate "$session_id" 99 2>/dev/null; then
        test_fail "Invalid epoch accepted"
    else
        test_pass
    fi
}

test_lease_transfer() {
    test_start "lease_transfer: increments epoch and changes owner"

    local session_id="lease-xfer-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    local old_epoch
    old_epoch=$(lease_get_epoch "$session_id")

    lease_transfer "$session_id" "machine2" > /dev/null

    local new_epoch
    new_epoch=$(lease_get_epoch "$session_id")

    local new_owner
    new_owner=$(lease_get_owner "$session_id")

    assert_equals "$((old_epoch + 1))" "$new_epoch" "Epoch not incremented" && \
    assert_equals "machine2" "$new_owner" "Owner not changed" && test_pass
}

test_lease_check_owner() {
    test_start "lease_check_owner: validates ownership"

    local session_id="lease-own-$(date +%s)"
    session_create "$session_id" "proj1" "machine1" > /dev/null

    if lease_check_owner "$session_id" "machine1" 2>/dev/null; then
        test_pass
    else
        test_fail "Valid owner rejected"
    fi
}

# Test audit_log.sh
test_audit_log() {
    test_start "audit_log: creates audit record"

    local session_id="audit-test-$(date +%s)"

    audit_log "test.event" "$session_id" '{"test": "data"}' 2>/dev/null

    local today
    today=$(date -u +"%Y-%m-%d")

    if [[ -f "$AUDIT_DIR/${today}.jsonl" ]]; then
        test_pass
    else
        test_fail "Audit file not created"
    fi
}

test_audit_query() {
    test_start "audit_query: retrieves audit records"

    local session_id="audit-query-$(date +%s)"

    audit_log "test.event" "$session_id" '{"test": "data"}' 2>/dev/null

    local records
    records=$(audit_query --session "$session_id")

    local count
    count=$(echo "$records" | jq 'length')

    assert_true "[[ $count -ge 1 ]]" "Expected at least 1 audit record" && test_pass
}

test_audit_session_created() {
    test_start "audit_session_created: logs session creation"

    local session_id="audit-create-$(date +%s)"

    audit_session_created "$session_id" "proj1" "machine1" 2>/dev/null

    local records
    records=$(audit_query --session "$session_id" --type "session.created")

    local count
    count=$(echo "$records" | jq 'length')

    assert_true "[[ $count -ge 1 ]]" "Expected session.created event" && test_pass
}

test_audit_lease_transferred() {
    test_start "audit_lease_transferred: logs lease transfer"

    local session_id="audit-xfer-$(date +%s)"

    audit_lease_transferred "$session_id" "machine1" "machine2" 1 2 "abc123" 2>/dev/null

    local records
    records=$(audit_query --session "$session_id" --type "session.lease_transferred")

    local count
    count=$(echo "$records" | jq 'length')

    assert_true "[[ $count -ge 1 ]]" "Expected lease_transferred event" && test_pass
}

# Run all tests
echo "=== Testing session_db.sh ==="
test_session_create
test_session_get
test_session_update
test_session_list
test_session_list_filter

echo ""
echo "=== Testing lease_manager.sh ==="
test_lease_validate
test_lease_validate_mismatch
test_lease_transfer
test_lease_check_owner

echo ""
echo "=== Testing audit_log.sh ==="
test_audit_log
test_audit_query
test_audit_session_created
test_audit_lease_transferred

# Summary
echo ""
echo "========================================"
echo "Tests run: $TESTS_RUN"
echo -e "${GREEN}Passed: $TESTS_PASSED${NC}"
if [[ $TESTS_FAILED -gt 0 ]]; then
    echo -e "${RED}Failed: $TESTS_FAILED${NC}"
    exit 1
else
    echo -e "${GREEN}All tests passed!${NC}"
    exit 0
fi
