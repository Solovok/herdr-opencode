#!/usr/bin/env bash
# Session management via orchestrator REST API

set -euo pipefail

# Orchestrator API base URL
ORCHESTRATOR_URL="${ORCHESTRATOR_URL:-http://localhost:8000}"
API_BASE="${ORCHESTRATOR_URL}/api/v1"

# HTTP client wrapper
api_call() {
    local method="$1"
    local endpoint="$2"
    local data="${3:-}"

    local curl_opts=(
        -s
        -X "$method"
        -H "Content-Type: application/json"
    )

    if [[ -n "$data" ]]; then
        curl_opts+=(-d "$data")
    fi

    local response
    local http_code

    response=$(curl "${curl_opts[@]}" -w "\n%{http_code}" "${API_BASE}${endpoint}")
    http_code=$(echo "$response" | tail -n1)
    response=$(echo "$response" | head -n-1)

    if [[ "$http_code" -ge 400 ]]; then
        echo "ERROR: API call failed (HTTP $http_code): $response" >&2
        return 1
    fi

    echo "$response"
}

# Create a new session
# Usage: session_create <logical_session_id> <project_id> <machine_id> [additional_json_fields]
session_create() {
    local session_id="$1"
    local project_id="$2"
    local machine_id="$3"
    local additional="${4-}"  # Empty if not provided

    # Default to {} if empty
    if [[ -z "$additional" ]]; then
        additional="{}"
    fi

    # Validate additional is valid JSON
    if ! echo "$additional" | jq . > /dev/null 2>&1; then
        echo "ERROR: additional_json_fields is not valid JSON: $additional" >&2
        return 1
    fi

    # Build request payload
    local payload
    payload=$(jq -n \
        --arg id "$session_id" \
        --arg project "$project_id" \
        --arg machine "$machine_id" \
        '{
            id: $id,
            project_id: $project,
            owner_machine_id: $machine
        }')

    # Merge additional fields if not empty object
    if [[ "$additional" != "{}" ]]; then
        payload=$(echo "$payload" | jq ". + $additional")
    fi

    # Call API
    api_call POST "/sessions" "$payload" | jq -r '.id'
}

# Read session data
# Usage: session_get <logical_session_id>
session_get() {
    local session_id="$1"
    api_call GET "/sessions/${session_id}"
}

# Update session fields
# Usage: session_update <logical_session_id> <json_updates>
session_update() {
    local session_id="$1"
    local updates="$2"

    # Send partial update via PATCH
    api_call PATCH "/sessions/${session_id}" "$updates" > /dev/null
}

# Delete session (not exposed in current API, placeholder)
# Usage: session_delete <logical_session_id>
session_delete() {
    local session_id="$1"
    echo "ERROR: Session deletion not supported via API" >&2
    return 1
}

# List all sessions
# Usage: session_list [--filter status=running]
session_list() {
    local filter_key=""
    local filter_value=""

    if [[ $# -gt 0 && "$1" == "--filter" ]]; then
        local filter="$2"
        filter_key="${filter%%=*}"
        filter_value="${filter#*=}"
    fi

    local sessions
    sessions=$(api_call GET "/sessions")

    if [[ -z "$filter_key" ]]; then
        echo "$sessions"
    else
        echo "$sessions" | jq "[.[] | select(.${filter_key} == \"${filter_value}\")]"
    fi
}

# Check if session exists
# Usage: session_exists <logical_session_id>
session_exists() {
    local session_id="$1"
    session_get "$session_id" > /dev/null 2>&1
}

# Get specific field value
# Usage: session_get_field <logical_session_id> <field_name>
session_get_field() {
    local session_id="$1"
    local field="$2"

    session_get "$session_id" | jq -r ".${field} // empty"
}

# Update status (uses dedicated endpoint)
# Usage: session_set_status <logical_session_id> <new_status>
session_set_status() {
    local session_id="$1"
    local new_status="$2"

    # Generate idempotency key
    local request_id="status-${session_id}-$(date +%s)"

    # Map to API endpoints
    case "$new_status" in
        paused)
            api_call POST "/sessions/${session_id}/pause" "{\"request_id\": \"$request_id\"}" > /dev/null
            ;;
        running)
            api_call POST "/sessions/${session_id}/resume" "{\"request_id\": \"$request_id\"}" > /dev/null
            ;;
        transfer_preparing|transfer_validating|transfer_committed)
            # Transfer states are managed by transfer endpoints
            session_update "$session_id" "{\"status\": \"$new_status\"}"
            ;;
        *)
            # Generic status update
            session_update "$session_id" "{\"status\": \"$new_status\"}"
            ;;
    esac
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        create) shift; session_create "$@" ;;
        get) shift; session_get "$@" ;;
        update) shift; session_update "$@" ;;
        delete) shift; session_delete "$@" ;;
        list) shift; session_list "$@" ;;
        exists) shift; session_exists "$@" ;;
        get-field) shift; session_get_field "$@" ;;
        set-status) shift; session_set_status "$@" ;;
        *)
            echo "Usage: $0 {create|get|update|delete|list|exists|get-field|set-status} [args]" >&2
            exit 1
            ;;
    esac
fi
