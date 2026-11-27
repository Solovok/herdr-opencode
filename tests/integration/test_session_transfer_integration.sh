#!/usr/bin/env bash
# Integration test: session_transfer.sh with orchestrator API

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# Colors for output
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Test configuration
ORCHESTRATOR_URL="${ORCHESTRATOR_URL:-http://localhost:8000}"
API_BASE="${ORCHESTRATOR_URL}/api/v1"

# Test counters
TESTS_RUN=0
TESTS_PASSED=0
TESTS_FAILED=0

# Test utilities
test_start() {
    local test_name="$1"
    echo -e "${YELLOW}TEST:${NC} $test_name"
    TESTS_RUN=$((TESTS_RUN + 1))
}

test_pass() {
    echo -e "${GREEN}✓ PASS${NC}"
    echo ""
    TESTS_PASSED=$((TESTS_PASSED + 1))
}

test_fail() {
    local reason="$1"
    echo -e "${RED}✗ FAIL:${NC} $reason"
    echo ""
    TESTS_FAILED=$((TESTS_FAILED + 1))
}

assert_eq() {
    local actual="$1"
    local expected="$2"
    local message="${3:-Assertion failed}"

    if [[ "$actual" != "$expected" ]]; then
        test_fail "$message: expected '$expected', got '$actual'"
        return 1
    fi
    return 0
}

assert_not_empty() {
    local value="$1"
    local message="${2:-Value is empty}"

    if [[ -z "$value" ]]; then
        test_fail "$message"
        return 1
    fi
    return 0
}

# Check orchestrator is running
check_orchestrator() {
    echo "Checking orchestrator availability at $ORCHESTRATOR_URL..."
    if ! curl -sf "$API_BASE/health" > /dev/null 2>&1; then
        echo -e "${RED}ERROR:${NC} Orchestrator is not running at $ORCHESTRATOR_URL"
        echo "Start it with: ./scripts/start-orchestrator.sh"
        exit 1
    fi
    echo -e "${GREEN}✓${NC} Orchestrator is running"
    echo ""
}

# Setup: Create test project and machines
setup_test_data() {
    echo "Setting up test data..."

    # Create test project
    TEST_PROJECT_ID="test-session-transfer"
    local project_response
    project_response=$(curl -sf -X POST "$API_BASE/projects" \
        -H "Content-Type: application/json" \
        -d "{
            \"id\": \"$TEST_PROJECT_ID\",
            \"name\": \"Test Session Transfer\",
            \"repo_url\": \"https://github.com/test/repo.git\"
        }" 2>&1 || echo "")

    # Ignore 409 (already exists) - that's fine for repeated test runs
    if [[ "$project_response" == *"409"* ]] || [[ "$project_response" == *"already exists"* ]]; then
        echo "  Project already exists (OK)"
    elif [[ -z "$project_response" ]] || [[ "$project_response" == *"error"* ]]; then
        echo "  WARNING: Could not create project: $project_response"
    fi

    # Create source machine
    TEST_SOURCE_MACHINE="test-source"
    local source_response
    source_response=$(curl -sf -X POST "$API_BASE/machines" \
        -H "Content-Type: application/json" \
        -d "{
            \"id\": \"$TEST_SOURCE_MACHINE\",
            \"name\": \"Test Source Machine\",
            \"platform\": \"linux\"
        }" 2>&1 || echo "")

    if [[ "$source_response" == *"409"* ]] || [[ "$source_response" == *"already exists"* ]]; then
        echo "  Source machine already exists (OK)"
    fi

    # Create target machine
    TEST_TARGET_MACHINE="test-target"
    local target_response
    target_response=$(curl -sf -X POST "$API_BASE/machines" \
        -H "Content-Type: application/json" \
        -d "{
            \"id\": \"$TEST_TARGET_MACHINE\",
            \"name\": \"Test Target Machine\",
            \"platform\": \"linux\"
        }" 2>&1 || echo "")

    if [[ "$target_response" == *"409"* ]] || [[ "$target_response" == *"already exists"* ]]; then
        echo "  Target machine already exists (OK)"
    fi

    echo "  Project ID: $TEST_PROJECT_ID"
    echo "  Source machine: $TEST_SOURCE_MACHINE"
    echo "  Target machine: $TEST_TARGET_MACHINE"
    echo ""
}

# Test 1: Create session via API
test_create_session() {
    test_start "Create session via session_api.sh"

    export ORCHESTRATOR_URL
    local session_id="test-session-$(date +%s)"

    echo "  DEBUG: ORCHESTRATOR_URL=$ORCHESTRATOR_URL" >&2
    echo "  DEBUG: PROJECT_ROOT=$PROJECT_ROOT" >&2
    echo "  DEBUG: session_id=$session_id" >&2

    local created_id
    created_id=$(bash "$PROJECT_ROOT/lib/session_api.sh" create \
        "$session_id" \
        "$TEST_PROJECT_ID" \
        "$TEST_SOURCE_MACHINE" \
        '{}' 2>&1)

    echo "  DEBUG: created_id=$created_id" >&2

    # Update with runtime_session_id after creation
    bash "$PROJECT_ROOT/lib/session_api.sh" update \
        "$session_id" \
        '{"runtime_session_id": "opencode-123"}'

    assert_eq "$created_id" "$session_id" "Session ID mismatch" || return 1

    # Verify session exists
    local session_data
    session_data=$(bash "$PROJECT_ROOT/lib/session_api.sh" get "$session_id")

    local status
    status=$(echo "$session_data" | jq -r '.status')
    assert_eq "$status" "created" "Status should be 'created'" || return 1

    local owner
    owner=$(echo "$session_data" | jq -r '.owner_machine_id')
    assert_eq "$owner" "$TEST_SOURCE_MACHINE" "Owner machine mismatch" || return 1

    TEST_SESSION_ID="$session_id"
    test_pass
}

# Test 2: Update session status
test_update_session_status() {
    test_start "Update session status"

    export ORCHESTRATOR_URL
    bash "$PROJECT_ROOT/lib/session_api.sh" set-status "$TEST_SESSION_ID" "paused"

    local session_data
    session_data=$(bash "$PROJECT_ROOT/lib/session_api.sh" get "$TEST_SESSION_ID")

    local status
    status=$(echo "$session_data" | jq -r '.status')
    assert_eq "$status" "paused" "Status should be 'paused'" || return 1

    # Resume
    bash "$PROJECT_ROOT/lib/session_api.sh" set-status "$TEST_SESSION_ID" "running"

    session_data=$(bash "$PROJECT_ROOT/lib/session_api.sh" get "$TEST_SESSION_ID")
    status=$(echo "$session_data" | jq -r '.status')
    assert_eq "$status" "ready" "Status should be 'ready' after resume" || return 1

    test_pass
}

# Test 3: Lease transfer
test_lease_transfer() {
    test_start "Lease transfer via API"

    export ORCHESTRATOR_URL

    # Get current epoch
    local old_epoch
    old_epoch=$(bash "$PROJECT_ROOT/lib/session_api.sh" get-field "$TEST_SESSION_ID" "lease_epoch")
    assert_not_empty "$old_epoch" "Lease epoch is empty" || return 1

    # Transfer lease
    local new_epoch
    new_epoch=$(bash "$PROJECT_ROOT/lib/lease_manager.sh" transfer \
        "$TEST_SESSION_ID" \
        "$TEST_TARGET_MACHINE")

    assert_not_empty "$new_epoch" "New epoch is empty" || return 1

    # Verify epoch incremented
    local expected_epoch=$((old_epoch + 1))
    assert_eq "$new_epoch" "$expected_epoch" "Epoch should increment" || return 1

    # Verify owner changed
    local new_owner
    new_owner=$(bash "$PROJECT_ROOT/lib/session_api.sh" get-field "$TEST_SESSION_ID" "owner_machine_id")
    assert_eq "$new_owner" "$TEST_TARGET_MACHINE" "Owner should be target machine" || return 1

    test_pass
}

# Test 4: Session transfer phases (Phase 1 only, without actual file operations)
test_transfer_phase1() {
    test_start "Session transfer Phase 1: Prepare"

    export ORCHESTRATOR_URL

    # Create a new session for transfer test
    local session_id="test-xfer-$(date +%s)"
    bash "$PROJECT_ROOT/lib/session_api.sh" create \
        "$session_id" \
        "$TEST_PROJECT_ID" \
        "$TEST_SOURCE_MACHINE" \
        '{}' > /dev/null

    # Source transfer_prepare function
    source "$PROJECT_ROOT/scripts/session_transfer.sh"

    # Run Phase 1
    local transfer_id
    transfer_id=$(transfer_prepare "$session_id" "$TEST_TARGET_MACHINE" "test")

    assert_not_empty "$transfer_id" "Transfer ID is empty" || return 1

    # Verify status changed
    local status
    status=$(bash "$PROJECT_ROOT/lib/session_api.sh" get-field "$session_id" "status")
    assert_eq "$status" "transfer_preparing" "Status should be 'transfer_preparing'" || return 1

    # Verify transfer metadata
    local transfer_target
    transfer_target=$(bash "$PROJECT_ROOT/lib/session_api.sh" get-field "$session_id" "transfer_target")
    assert_eq "$transfer_target" "$TEST_TARGET_MACHINE" "Transfer target mismatch" || return 1

    test_pass
}

# Test 5: Events are recorded
test_events_recorded() {
    test_start "Events are recorded for session operations"

    export ORCHESTRATOR_URL

    # Create a new session
    local session_id="test-events-$(date +%s)"
    bash "$PROJECT_ROOT/lib/session_api.sh" create \
        "$session_id" \
        "$TEST_PROJECT_ID" \
        "$TEST_SOURCE_MACHINE" \
        '{}' > /dev/null

    # Pause session
    bash "$PROJECT_ROOT/lib/session_api.sh" set-status "$session_id" "paused"

    # Get events
    local events
    events=$(curl -sf "$API_BASE/sessions/${session_id}/events")

    local event_count
    event_count=$(echo "$events" | jq '. | length')

    # Should have at least 2 events: created, paused
    if [[ "$event_count" -lt 2 ]]; then
        test_fail "Expected at least 2 events, got $event_count"
        return 1
    fi

    test_pass
}

# Main test execution
main() {
    echo "========================================="
    echo "Session Transfer Integration Tests"
    echo "========================================="
    echo ""

    check_orchestrator
    setup_test_data

    # Run tests
    test_create_session
    test_update_session_status
    test_lease_transfer
    test_transfer_phase1
    test_events_recorded

    # Summary
    echo "========================================="
    echo "Test Summary"
    echo "========================================="
    echo "Total:  $TESTS_RUN"
    echo -e "${GREEN}Passed: $TESTS_PASSED${NC}"

    if [[ $TESTS_FAILED -gt 0 ]]; then
        echo -e "${RED}Failed: $TESTS_FAILED${NC}"
        exit 1
    else
        echo -e "${GREEN}All tests passed!${NC}"
        exit 0
    fi
}

main "$@"
