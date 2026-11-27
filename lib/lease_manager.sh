#!/usr/bin/env bash
# Execution lease management

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/session_api.sh"

# Orchestrator API base URL
ORCHESTRATOR_URL="${ORCHESTRATOR_URL:-http://localhost:8000}"
API_BASE="${ORCHESTRATOR_URL}/api/v1"

# Validate lease epoch
# Returns 0 if request epoch matches current, 1 otherwise
# Usage: lease_validate <logical_session_id> <request_epoch>
lease_validate() {
    local session_id="$1"
    local request_epoch="$2"

    local current_epoch
    current_epoch=$(session_get_field "$session_id" "lease_epoch")

    if [[ -z "$current_epoch" ]]; then
        echo "ERROR: Session $session_id has no lease_epoch" >&2
        return 1
    fi

    if [[ "$request_epoch" != "$current_epoch" ]]; then
        echo "ERROR: Lease epoch mismatch for $session_id: request=$request_epoch, current=$current_epoch" >&2
        return 1
    fi

    return 0
}

# Increment lease epoch and transfer ownership (uses dedicated API endpoint)
# Usage: lease_transfer <logical_session_id> <new_owner_machine_id>
lease_transfer() {
    local session_id="$1"
    local new_owner="$2"

    if ! session_exists "$session_id"; then
        echo "ERROR: Session $session_id not found" >&2
        return 1
    fi

    # Generate idempotency key
    local request_id="transfer-${session_id}-$(date +%s)"

    # Build transfer request
    local payload
    payload=$(jq -n \
        --arg target "$new_owner" \
        --arg req_id "$request_id" \
        '{
            target_machine_id: $target,
            request_id: $req_id
        }')

    # Call dedicated transfer endpoint (atomic operation on server)
    local response
    response=$(curl -s -X POST \
        -H "Content-Type: application/json" \
        -d "$payload" \
        "${API_BASE}/sessions/${session_id}/transfer")

    # Extract new epoch from response
    echo "$response" | jq -r '.lease_epoch'
}

# Get current owner
# Usage: lease_get_owner <logical_session_id>
lease_get_owner() {
    local session_id="$1"
    session_get_field "$session_id" "owner_machine_id"
}

# Get current lease epoch
# Usage: lease_get_epoch <logical_session_id>
lease_get_epoch() {
    local session_id="$1"
    session_get_field "$session_id" "lease_epoch"
}

# Check if machine owns the lease
# Usage: lease_check_owner <logical_session_id> <machine_id>
lease_check_owner() {
    local session_id="$1"
    local machine_id="$2"

    local current_owner
    current_owner=$(lease_get_owner "$session_id")

    if [[ "$current_owner" != "$machine_id" ]]; then
        echo "ERROR: Machine $machine_id does not own lease for $session_id (owner: $current_owner)" >&2
        return 1
    fi

    return 0
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        validate) shift; lease_validate "$@" ;;
        transfer) shift; lease_transfer "$@" ;;
        get-owner) shift; lease_get_owner "$@" ;;
        get-epoch) shift; lease_get_epoch "$@" ;;
        check-owner) shift; lease_check_owner "$@" ;;
        *)
            echo "Usage: $0 {validate|transfer|get-owner|get-epoch|check-owner} [args]" >&2
            exit 1
            ;;
    esac
fi
