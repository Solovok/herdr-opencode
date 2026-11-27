#!/usr/bin/env bash
# Audit logging for critical session operations

set -euo pipefail

AUDIT_DIR="${AUDIT_DIR:-$(dirname "$0")/../data/audit}"

# Log an audit event
# Usage: audit_log <event_type> <session_id> <details_json>
audit_log() {
    local event_type="$1"
    local session_id="$2"
    local details="${3:-'{}'}"

    # Validate JSON
    if ! echo "$details" | jq . > /dev/null 2>&1; then
        echo "ERROR: Invalid JSON in details: $details" >&2
        return 1
    fi

    local timestamp
    timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

    local date_part
    date_part=$(date -u +"%Y-%m-%d")

    local audit_file="$AUDIT_DIR/${date_part}.jsonl"

    local event_id
    event_id=$(uuidgen 2>/dev/null || cat /proc/sys/kernel/random/uuid)

    # Get initiator info
    local initiator="${USER}@$(hostname)"

    local audit_record
    audit_record=$(jq -n \
        --arg event_id "$event_id" \
        --arg timestamp "$timestamp" \
        --arg event_type "$event_type" \
        --arg session_id "$session_id" \
        --arg initiator "$initiator" \
        --arg details_raw "$details" \
        '{
            event_id: $event_id,
            timestamp: $timestamp,
            event_type: $event_type,
            logical_session_id: $session_id,
            initiator: $initiator,
            details: ($details_raw | fromjson)
        }')

    # Append to daily log file (JSONL format)
    echo "$audit_record" >> "$audit_file"

    # Also print to stderr for immediate visibility
    echo "[AUDIT] $event_type: $session_id" >&2
}

# Log session creation
# Usage: audit_session_created <session_id> <project_id> <machine_id>
audit_session_created() {
    local session_id="$1"
    local project_id="$2"
    local machine_id="$3"

    local details
    details=$(jq -n \
        --arg project_id "$project_id" \
        --arg machine_id "$machine_id" \
        '{project_id: $project_id, owner_machine_id: $machine_id}')

    audit_log "session.created" "$session_id" "$details"
}

# Log lease transfer
# Usage: audit_lease_transferred <session_id> <from_machine> <to_machine> <old_epoch> <new_epoch> <commit_sha>
audit_lease_transferred() {
    local session_id="$1"
    local from_machine="$2"
    local to_machine="$3"
    local old_epoch="$4"
    local new_epoch="$5"
    local commit_sha="${6:-unknown}"

    local details
    details=$(jq -n \
        --arg from "$from_machine" \
        --arg to "$to_machine" \
        --argjson old_epoch "$old_epoch" \
        --argjson new_epoch "$new_epoch" \
        --arg commit_sha "$commit_sha" \
        '{
            from_machine: $from,
            to_machine: $to,
            old_lease_epoch: $old_epoch,
            new_lease_epoch: $new_epoch,
            commit_sha: $commit_sha
        }')

    audit_log "session.lease_transferred" "$session_id" "$details"
}

# Log transfer failure
# Usage: audit_transfer_failed <session_id> <from_machine> <to_machine> <reason>
audit_transfer_failed() {
    local session_id="$1"
    local from_machine="$2"
    local to_machine="$3"
    local reason="$4"

    local details
    details=$(jq -n \
        --arg from "$from_machine" \
        --arg to "$to_machine" \
        --arg reason "$reason" \
        '{
            from_machine: $from,
            to_machine: $to,
            failure_reason: $reason
        }')

    audit_log "session.transfer_failed" "$session_id" "$details"
}

# Log status change
# Usage: audit_status_changed <session_id> <old_status> <new_status>
audit_status_changed() {
    local session_id="$1"
    local old_status="$2"
    local new_status="$3"

    local details
    details=$(jq -n \
        --arg old "$old_status" \
        --arg new "$new_status" \
        '{old_status: $old, new_status: $new}')

    audit_log "session.status_changed" "$session_id" "$details"
}

# Query audit log
# Usage: audit_query [--session <session_id>] [--type <event_type>] [--date <YYYY-MM-DD>]
audit_query() {
    local session_filter=""
    local type_filter=""
    local date_filter=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --session)
                session_filter="$2"
                shift 2
                ;;
            --type)
                type_filter="$2"
                shift 2
                ;;
            --date)
                date_filter="$2"
                shift 2
                ;;
            *)
                echo "ERROR: Unknown option $1" >&2
                return 1
                ;;
        esac
    done

    local files
    if [[ -n "$date_filter" ]]; then
        files=("$AUDIT_DIR/${date_filter}.jsonl")
    else
        files=("$AUDIT_DIR"/*.jsonl)
    fi

    # Check if any files exist
    if [[ ! -f "${files[0]}" ]]; then
        echo "[]"
        return 0
    fi

    local jq_filter="."

    if [[ -n "$session_filter" ]]; then
        jq_filter="$jq_filter | select(.logical_session_id == \"$session_filter\")"
    fi

    if [[ -n "$type_filter" ]]; then
        jq_filter="$jq_filter | select(.event_type == \"$type_filter\")"
    fi

    cat "${files[@]}" 2>/dev/null | jq -s "map($jq_filter)" || echo "[]"
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        log) shift; audit_log "$@" ;;
        session-created) shift; audit_session_created "$@" ;;
        lease-transferred) shift; audit_lease_transferred "$@" ;;
        transfer-failed) shift; audit_transfer_failed "$@" ;;
        status-changed) shift; audit_status_changed "$@" ;;
        query) shift; audit_query "$@" ;;
        *)
            echo "Usage: $0 {log|session-created|lease-transferred|transfer-failed|status-changed|query} [args]" >&2
            exit 1
            ;;
    esac
fi
