#!/usr/bin/env bash
# OpenCode transcript export/import wrapper

set -euo pipefail

# Export session transcript
# Usage: transcript_export <session_id> <output_file>
transcript_export() {
    local session_id="$1"
    local output_file="$2"

    # Create output directory if needed
    mkdir -p "$(dirname "$output_file")"

    # Export with sanitization (redacts sensitive data)
    if ! opencode session export --sanitize "$session_id" > "$output_file" 2>/dev/null; then
        echo "ERROR: Failed to export session $session_id" >&2
        return 1
    fi

    # Verify output is valid JSON
    if ! jq empty "$output_file" 2>/dev/null; then
        echo "ERROR: Exported data is not valid JSON" >&2
        rm -f "$output_file"
        return 1
    fi

    echo "$output_file"
}

# Import session transcript
# Usage: transcript_import <json_file> <project_dir>
transcript_import() {
    local json_file="$1"
    local project_dir="$2"

    # Verify input file exists and is valid JSON
    if [[ ! -f "$json_file" ]]; then
        echo "ERROR: Input file not found: $json_file" >&2
        return 1
    fi

    if ! jq empty "$json_file" 2>/dev/null; then
        echo "ERROR: Input file is not valid JSON" >&2
        return 1
    fi

    # Import into project directory
    if ! opencode session import --directory "$project_dir" "$json_file" 2>&1; then
        echo "ERROR: Failed to import session" >&2
        return 1
    fi

    echo "Session imported successfully"
}

# Get current OpenCode session ID
# Usage: transcript_get_current_session
transcript_get_current_session() {
    # Try to get from OpenCode session list
    local session_id
    session_id=$(opencode session list 2>/dev/null | head -1 | awk '{print $1}' || echo "")

    if [[ -z "$session_id" ]]; then
        echo "ERROR: No active OpenCode session found" >&2
        return 1
    fi

    echo "$session_id"
}

# List all sessions in current project
# Usage: transcript_list_sessions
transcript_list_sessions() {
    opencode session list 2>/dev/null || {
        echo "ERROR: Failed to list sessions" >&2
        return 1
    }
}

# Verify transcript integrity
# Usage: transcript_verify <json_file>
transcript_verify() {
    local json_file="$1"

    if [[ ! -f "$json_file" ]]; then
        echo "ERROR: File not found: $json_file" >&2
        return 1
    fi

    # Check JSON validity
    if ! jq empty "$json_file" 2>/dev/null; then
        echo "ERROR: Invalid JSON" >&2
        return 1
    fi

    # Check for required fields
    local has_messages
    has_messages=$(jq 'has("messages")' "$json_file" 2>/dev/null || echo "false")

    if [[ "$has_messages" != "true" ]]; then
        echo "ERROR: Missing required field: messages" >&2
        return 1
    fi

    # Get transcript info
    local message_count
    local export_time

    message_count=$(jq '.messages | length' "$json_file" 2>/dev/null || echo "0")
    export_time=$(jq -r '.exportedAt // "unknown"' "$json_file" 2>/dev/null || echo "unknown")

    jq -n \
        --argjson message_count "$message_count" \
        --arg export_time "$export_time" \
        '{
            valid: true,
            message_count: $message_count,
            exported_at: $export_time
        }'
}

# Check for secrets in transcript (additional safety check)
# Usage: transcript_check_secrets <json_file>
transcript_check_secrets() {
    local json_file="$1"

    if [[ ! -f "$json_file" ]]; then
        echo "ERROR: File not found: $json_file" >&2
        return 1
    fi

    # Patterns that might indicate secrets (basic check, --sanitize should handle this)
    local patterns=(
        "BEGIN.*PRIVATE KEY"
        "api[_-]?key"
        "secret[_-]?key"
        "password"
        "token"
        "AUTH.*="
    )

    local found=false
    for pattern in "${patterns[@]}"; do
        if grep -qi "$pattern" "$json_file"; then
            echo "WARNING: Potential secret pattern found: $pattern" >&2
            found=true
        fi
    done

    if $found; then
        return 1
    fi

    echo "No obvious secrets detected"
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        export) shift; transcript_export "$@" ;;
        import) shift; transcript_import "$@" ;;
        get-current) shift; transcript_get_current_session "$@" ;;
        list) shift; transcript_list_sessions "$@" ;;
        verify) shift; transcript_verify "$@" ;;
        check-secrets) shift; transcript_check_secrets "$@" ;;
        *)
            echo "Usage: $0 {export|import|get-current|list|verify|check-secrets} [args]" >&2
            exit 1
            ;;
    esac
fi
