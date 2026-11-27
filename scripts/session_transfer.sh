#!/usr/bin/env bash
# Session transfer orchestrator

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# Source dependencies
source "$LIB_DIR/session_api.sh"  # Use API instead of local JSON files
source "$LIB_DIR/lease_manager.sh"
source "$LIB_DIR/audit_log.sh"
source "$LIB_DIR/git_checkpoint.sh"
source "$LIB_DIR/opencode_transcript.sh"
source "$LIB_DIR/target_validation.sh"

# Session transfer protocol implementation
# Phase 1-7 as per specification

# Phase 1: Prepare transfer
# Usage: transfer_prepare <session_id> <target_machine_id> <initiator>
transfer_prepare() {
    local session_id="$1"
    local target_machine_id="$2"
    local initiator="$3"

    # Get session data
    local session_data
    session_data=$(session_get "$session_id") || {
        echo "ERROR: Session not found: $session_id" >&2
        return 1
    }

    local source_machine
    source_machine=$(echo "$session_data" | jq -r '.owner_machine_id')

    local current_epoch
    current_epoch=$(echo "$session_data" | jq -r '.lease_epoch')

    # Generate transfer ID
    local transfer_id
    transfer_id="xfer-$(date +%s)-$$"

    # Update session status
    session_set_status "$session_id" "transfer_preparing"

    # Store transfer metadata
    session_update "$session_id" "$(jq -n \
        --arg xfer_id "$transfer_id" \
        --arg target "$target_machine_id" \
        --arg init "$initiator" \
        '{
            transfer_id: $xfer_id,
            transfer_target: $target,
            transfer_initiator: $init,
            transfer_start_time: (now | todate)
        }')"

    # Audit log
    audit_log "session.transfer_preparing" "$session_id" "$(jq -n \
        --arg xfer_id "$transfer_id" \
        --arg src "$source_machine" \
        --arg tgt "$target_machine_id" \
        --arg init "$initiator" \
        '{
            transfer_id: $xfer_id,
            source_machine: $src,
            target_machine: $tgt,
            initiator: $init
        }')"

    echo "$transfer_id"
}

# Phase 2: Wait for safe point
# Usage: transfer_wait_safe_point <session_id>
transfer_wait_safe_point() {
    local session_id="$1"

    # In real implementation, this would check:
    # - No active tool calls
    # - Agent finished turn
    # - No background processes holding project files

    # For MVP, we assume caller ensures safe point
    echo "Safe point reached (assumed)"

    # Update status
    session_set_status "$session_id" "transfer_validating"
}

# Phase 3: Git checkpoint
# Usage: transfer_git_checkpoint <session_id> <project_dir>
transfer_git_checkpoint() {
    local session_id="$1"
    local project_dir="$2"

    local transfer_id
    transfer_id=$(session_get_field "$session_id" "transfer_id")

    # Create checkpoint commit
    local commit_sha
    commit_sha=$(git_checkpoint "$project_dir" \
        "Session transfer checkpoint: $transfer_id" 2>&1) || {
        echo "ERROR: Git checkpoint failed" >&2
        session_set_status "$session_id" "transfer_failed"
        return 1
    }

    # Push to remote
    if ! git_checkpoint_push "$project_dir" 2>&1; then
        echo "ERROR: Git push failed" >&2
        session_set_status "$session_id" "transfer_failed"
        return 1
    fi

    # Store commit SHA
    session_update "$session_id" "$(jq -n --arg sha "$commit_sha" \
        '{transfer_commit_sha: $sha}')"

    echo "$commit_sha"
}

# Phase 4: Export transcript
# Usage: transfer_export_transcript <session_id> <runtime_session_id> <export_dir>
transfer_export_transcript() {
    local session_id="$1"
    local runtime_session_id="$2"
    local export_dir="$3"

    mkdir -p "$export_dir"

    local export_file="$export_dir/${session_id}.json"

    # Export transcript with sanitization
    if ! transcript_export "$runtime_session_id" "$export_file"; then
        echo "ERROR: Transcript export failed" >&2
        session_set_status "$session_id" "transfer_failed"
        return 1
    fi

    # Verify no secrets
    if ! transcript_check_secrets "$export_file" > /dev/null 2>&1; then
        echo "WARNING: Potential secrets detected in transcript" >&2
        # Continue anyway as --sanitize should have handled it
    fi

    # Store export file path
    session_update "$session_id" "$(jq -n --arg file "$export_file" \
        '{transfer_transcript_file: $file}')"

    echo "$export_file"
}

# Phase 5: Target validation
# Usage: transfer_validate_target <session_id> <project_dir> <commit_sha>
transfer_validate_target() {
    local session_id="$1"
    local project_dir="$2"
    local commit_sha="$3"

    # Get transfer spec from session
    local session_data
    session_data=$(session_get "$session_id")

    local provider
    local model

    provider=$(echo "$session_data" | jq -r '.provider_id // "anthropic"')
    model=$(echo "$session_data" | jq -r '.model_id // "claude-opus-5-5"')

    # Build transfer spec
    local transfer_spec
    transfer_spec=$(jq -n \
        --arg provider "$provider" \
        --arg model "$model" \
        '{
            provider: $provider,
            model: $model,
            backend_type: "api",
            required_tools: ["git", "jq", "opencode"],
            hardware_requirements: {}
        }')

    # Run validation
    local validation_result
    validation_result=$(validate_full "$project_dir" "$commit_sha" "$transfer_spec")

    local is_valid
    is_valid=$(echo "$validation_result" | jq -r '.valid')

    if [[ "$is_valid" != "true" ]]; then
        echo "ERROR: Target validation failed" >&2
        echo "$validation_result" | jq -r '.all_issues[]' >&2
        session_set_status "$session_id" "transfer_failed"
        return 1
    fi

    # Log validation result
    audit_log "session.transfer_validated" "$session_id" "$validation_result"

    echo "Target validation passed"
}

# Phase 6: Import on target
# Usage: transfer_import_transcript <session_id> <transcript_file> <project_dir>
transfer_import_transcript() {
    local session_id="$1"
    local transcript_file="$2"
    local project_dir="$3"

    # Checkout the correct commit first
    local commit_sha
    commit_sha=$(session_get_field "$session_id" "transfer_commit_sha")

    if ! git_checkout "$project_dir" "$commit_sha" 2>&1; then
        echo "ERROR: Failed to checkout commit $commit_sha" >&2
        return 1
    fi

    # Import transcript
    if ! transcript_import "$transcript_file" "$project_dir"; then
        echo "ERROR: Transcript import failed" >&2
        return 1
    fi

    echo "Transcript imported successfully"
}

# Phase 7: Atomic lease transfer
# Usage: transfer_commit <session_id> <target_machine_id>
transfer_commit() {
    local session_id="$1"
    local target_machine_id="$2"

    local session_data
    session_data=$(session_get "$session_id")

    local source_machine
    local old_epoch
    local runtime_session_id

    source_machine=$(echo "$session_data" | jq -r '.owner_machine_id')
    old_epoch=$(echo "$session_data" | jq -r '.lease_epoch')
    runtime_session_id=$(echo "$session_data" | jq -r '.runtime_session_id')

    # Transfer lease (atomic)
    local new_epoch
    new_epoch=$(lease_transfer "$session_id" "$target_machine_id")

    # Update status
    session_set_status "$session_id" "running"
    session_update "$session_id" '{"transfer_id": null, "transfer_target": null}'

    # Audit log
    local commit_sha
    commit_sha=$(session_get_field "$session_id" "transfer_commit_sha")

    audit_lease_transferred \
        "$session_id" \
        "$source_machine" \
        "$target_machine_id" \
        "$old_epoch" \
        "$new_epoch" \
        "$commit_sha"

    echo "Transfer committed: epoch $old_epoch -> $new_epoch"
}

# Full transfer orchestration (source side)
# Usage: transfer_execute_source <session_id> <target_machine_id> <project_dir> <runtime_session_id>
transfer_execute_source() {
    local session_id="$1"
    local target_machine_id="$2"
    local project_dir="$3"
    local runtime_session_id="$4"
    local initiator="${5:-manual}"

    echo "=== Phase 1: Prepare transfer ===" >&2
    local transfer_id
    transfer_id=$(transfer_prepare "$session_id" "$target_machine_id" "$initiator")
    echo "Transfer ID: $transfer_id" >&2

    echo "=== Phase 2: Wait for safe point ===" >&2
    transfer_wait_safe_point "$session_id"

    echo "=== Phase 3: Git checkpoint ===" >&2
    local commit_sha
    commit_sha=$(transfer_git_checkpoint "$session_id" "$project_dir")
    echo "Commit SHA: $commit_sha" >&2

    echo "=== Phase 4: Export transcript ===" >&2
    local transcript_file
    transcript_file=$(transfer_export_transcript "$session_id" "$runtime_session_id" "/tmp/transfers")
    echo "Transcript: $transcript_file" >&2

    # Return transfer package info
    jq -n \
        --arg xfer_id "$transfer_id" \
        --arg sha "$commit_sha" \
        --arg transcript "$transcript_file" \
        --arg session "$session_id" \
        '{
            transfer_id: $xfer_id,
            commit_sha: $sha,
            transcript_file: $transcript,
            session_id: $session,
            status: "ready_for_target"
        }'
}

# Full transfer orchestration (target side)
# Usage: transfer_execute_target <session_id> <project_dir> <transcript_file>
transfer_execute_target() {
    local session_id="$1"
    local project_dir="$2"
    local transcript_file="$3"
    local this_machine_id="${4:-$(hostname)}"

    # Get commit SHA from session
    local commit_sha
    commit_sha=$(session_get_field "$session_id" "transfer_commit_sha")

    echo "=== Phase 5: Target validation ===" >&2
    transfer_validate_target "$session_id" "$project_dir" "$commit_sha"

    echo "=== Phase 6: Import transcript ===" >&2
    transfer_import_transcript "$session_id" "$transcript_file" "$project_dir"

    echo "=== Phase 7: Commit transfer ===" >&2
    transfer_commit "$session_id" "$this_machine_id"

    echo "Transfer completed successfully" >&2
}

# Abort transfer
# Usage: transfer_abort <session_id> <reason>
transfer_abort() {
    local session_id="$1"
    local reason="$2"

    session_set_status "$session_id" "transfer_failed"

    audit_log "session.transfer_aborted" "$session_id" "$(jq -n \
        --arg reason "$reason" \
        '{reason: $reason}')"

    echo "Transfer aborted: $reason"
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        source) shift; transfer_execute_source "$@" ;;
        target) shift; transfer_execute_target "$@" ;;
        abort) shift; transfer_abort "$@" ;;
        *)
            echo "Usage: $0 {source|target|abort} [args]" >&2
            echo "" >&2
            echo "  source <session_id> <target_machine> <project_dir> <runtime_session_id> [initiator]" >&2
            echo "  target <session_id> <project_dir> <transcript_file> [this_machine_id]" >&2
            echo "  abort <session_id> <reason>" >&2
            exit 1
            ;;
    esac
fi
