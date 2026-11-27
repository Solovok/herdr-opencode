#!/usr/bin/env bash
# Test framework for bash scripts

# Color codes
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Test counters
TESTS_RUN=0
TESTS_PASSED=0
CURRENT_TEST=""

# Test lifecycle
test_start() {
    CURRENT_TEST="$1"
    echo -e "${YELLOW}▶ $CURRENT_TEST${NC}"
    TESTS_RUN=$((TESTS_RUN + 1))
}

test_pass() {
    echo -e "${GREEN}✓ PASS${NC}"
    TESTS_PASSED=$((TESTS_PASSED + 1))
}

test_fail() {
    local message="${1:-Test failed}"
    echo -e "${RED}✗ FAIL: $message${NC}"
}

# Assertions
assert_equals() {
    local expected="$1"
    local actual="$2"
    local message="${3:-Expected '$expected', got '$actual'}"

    if [[ "$expected" == "$actual" ]]; then
        return 0
    else
        test_fail "$message"
        return 1
    fi
}

assert_not_equals() {
    local not_expected="$1"
    local actual="$2"
    local message="${3:-Expected not '$not_expected', got '$actual'}"

    if [[ "$not_expected" != "$actual" ]]; then
        return 0
    else
        test_fail "$message"
        return 1
    fi
}

assert_true() {
    local condition="$1"
    local message="${2:-Condition failed: $condition}"

    if eval "$condition"; then
        return 0
    else
        test_fail "$message"
        return 1
    fi
}

assert_false() {
    local condition="$1"
    local message="${2:-Expected condition to be false: $condition}"

    if ! eval "$condition"; then
        return 0
    else
        test_fail "$message"
        return 1
    fi
}

assert_contains() {
    local haystack="$1"
    local needle="$2"
    local message="${3:-Expected to contain '$needle'}"

    if [[ "$haystack" == *"$needle"* ]]; then
        return 0
    else
        test_fail "$message"
        return 1
    fi
}

# Test summary
test_summary() {
    echo ""
    echo "========================================"
    echo "Tests run: $TESTS_RUN"
    echo -e "${GREEN}Passed: $TESTS_PASSED${NC}"

    if [[ $TESTS_PASSED -eq $TESTS_RUN ]]; then
        echo -e "${GREEN}All tests passed!${NC}"
        return 0
    else
        local failed=$((TESTS_RUN - TESTS_PASSED))
        echo -e "${RED}Failed: $failed${NC}"
        return 1
    fi
}
