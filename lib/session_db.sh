#!/usr/bin/env bash
# Session database management (JSON file-based)

set -euo pipefail

SESSIONS_DIR="${SESSIONS_DIR:-$(dirname "$0")/../data/sessions}"

# Create a new session
# Usage: session_create <logical_session_id> <project_id> <machine_id> [additional_json_fields]
session_create() {
    local session_id="$1"
    local project_id="$2"
    local machine_id="$3"
    local additional="${4:-{}}"

    local session_file="$SESSIONS_DIR/${session_id}.json"

    if [[ -f "$session_file" ]]; then
        echo "ERROR: Session $session_id already exists" >&2
        return 1
    fi

    local timestamp
    timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

    # Merge base fields with additional
    cat > "$session_file" << EOF
{
  "logical_session_id": "$session_id",
  "status": "created",
  "project_id": "$project_id",
  "owner_machine_id": "$machine_id",
  "lease_epoch": 1,
  "created_at": "$timestamp",
  "updated_at": "$timestamp"
}
EOF

    # Merge additional fields if provided
    if [[ "$additional" != "{}" ]]; then
        local temp_file
        temp_file=$(mktemp)
        jq -s '.[0] * .[1]' "$session_file" <(echo "$additional") > "$temp_file"
        mv "$temp_file" "$session_file"
    fi

    echo "$session_id"
}

# Read session data
# Usage: session_get <logical_session_id>
session_get() {
    local session_id="$1"
    local session_file="$SESSIONS_DIR/${session_id}.json"

    if [[ ! -f "$session_file" ]]; then
        echo "ERROR: Session $session_id not found" >&2
        return 1
    fi

    cat "$session_file"
}

# Update session fields
# Usage: session_update <logical_session_id> <json_updates>
session_update() {
    local session_id="$1"
    local updates="$2"
    local session_file="$SESSIONS_DIR/${session_id}.json"

    if [[ ! -f "$session_file" ]]; then
        echo "ERROR: Session $session_id not found" >&2
        return 1
    fi

    local timestamp
    timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

    # Update timestamp
    updates=$(echo "$updates" | jq ". + {updated_at: \"$timestamp\"}")

    local temp_file
    temp_file=$(mktemp)
    jq -s '.[0] * .[1]' "$session_file" <(echo "$updates") > "$temp_file"
    mv "$temp_file" "$session_file"
}

# Delete session
# Usage: session_delete <logical_session_id>
session_delete() {
    local session_id="$1"
    local session_file="$SESSIONS_DIR/${session_id}.json"

    if [[ ! -f "$session_file" ]]; then
        echo "ERROR: Session $session_id not found" >&2
        return 1
    fi

    rm "$session_file"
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

    if [[ -z "$filter_key" ]]; then
        # List all
        jq -s '.' "$SESSIONS_DIR"/*.json 2>/dev/null || echo "[]"
    else
        # Filter
        jq -s "[.[] | select(.${filter_key} == \"${filter_value}\")]" "$SESSIONS_DIR"/*.json 2>/dev/null || echo "[]"
    fi
}

# Check if session exists
# Usage: session_exists <logical_session_id>
session_exists() {
    local session_id="$1"
    local session_file="$SESSIONS_DIR/${session_id}.json"
    [[ -f "$session_file" ]]
}

# Get specific field value
# Usage: session_get_field <logical_session_id> <field_name>
session_get_field() {
    local session_id="$1"
    local field="$2"

    session_get "$session_id" | jq -r ".${field} // empty"
}

# Update status
# Usage: session_set_status <logical_session_id> <new_status>
session_set_status() {
    local session_id="$1"
    local new_status="$2"

    session_update "$session_id" "{\"status\": \"$new_status\"}"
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
