#!/usr/bin/env bash
# Target machine validation for session transfer

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/git_checkpoint.sh"

# Validate target machine can accept session
# Usage: validate_target <project_dir> <commit_sha> <required_tools> <hardware_requirements>
validate_target() {
    local project_dir="$1"
    local commit_sha="$2"
    local required_tools="${3:-[]}"
    local hardware_reqs="${4:-{}}"

    local validation_result='{"valid": true, "issues": []}'

    # Check 1: Project directory exists and is git repo
    if [[ ! -d "$project_dir" ]]; then
        validation_result=$(echo "$validation_result" | jq '.valid = false | .issues += ["Project directory not found"]')
    elif ! git -C "$project_dir" rev-parse --git-dir > /dev/null 2>&1; then
        validation_result=$(echo "$validation_result" | jq '.valid = false | .issues += ["Not a git repository"]')
    fi

    # Check 2: Can fetch and checkout commit
    if [[ $(echo "$validation_result" | jq -r '.valid') == "true" ]]; then
        if ! git_verify_commit "$project_dir" "$commit_sha" 2>/dev/null; then
            # Try to fetch first
            if git -C "$project_dir" remote get-url origin > /dev/null 2>&1; then
                git -C "$project_dir" fetch origin 2>/dev/null || true
            fi

            # Check again
            if ! git_verify_commit "$project_dir" "$commit_sha" 2>/dev/null; then
                validation_result=$(echo "$validation_result" | jq --arg sha "$commit_sha" \
                    '.valid = false | .issues += ["Commit not found: \($sha)"]')
            fi
        fi
    fi

    # Check 3: Working directory is clean (or can be made clean)
    if [[ $(echo "$validation_result" | jq -r '.valid') == "true" ]]; then
        if ! git_is_clean "$project_dir" 2>/dev/null; then
            validation_result=$(echo "$validation_result" | jq \
                '.issues += ["Working directory has uncommitted changes (can be stashed)"]')
        fi
    fi

    # Check 4: Required tools available
    if [[ "$required_tools" != "[]" ]]; then
        local tools
        tools=$(echo "$required_tools" | jq -r '.[]')

        while IFS= read -r tool; do
            if ! command -v "$tool" > /dev/null 2>&1; then
                validation_result=$(echo "$validation_result" | jq --arg tool "$tool" \
                    '.valid = false | .issues += ["Required tool not found: \($tool)"]')
            fi
        done <<< "$tools"
    fi

    # Check 5: Hardware requirements (basic checks)
    if [[ "$hardware_reqs" != "{}" ]]; then
        # Check available disk space
        local min_disk_gb
        min_disk_gb=$(echo "$hardware_reqs" | jq -r '.min_disk_gb // 0')

        if [[ "$min_disk_gb" != "0" ]]; then
            local available_gb
            available_gb=$(df "$project_dir" | tail -1 | awk '{print int($4/1024/1024)}')

            if [[ "$available_gb" -lt "$min_disk_gb" ]]; then
                validation_result=$(echo "$validation_result" | jq --arg req "$min_disk_gb" --arg avail "$available_gb" \
                    '.valid = false | .issues += ["Insufficient disk space: need \($req)GB, have \($avail)GB"]')
            fi
        fi

        # Check for specific hardware (placeholder for actual checks)
        local required_hardware
        required_hardware=$(echo "$hardware_reqs" | jq -r '.hardware // [] | .[]')

        if [[ -n "$required_hardware" ]]; then
            while IFS= read -r hw; do
                validation_result=$(echo "$validation_result" | jq --arg hw "$hw" \
                    '.issues += ["Hardware requirement not validated: \($hw)"]')
            done <<< "$required_hardware"
        fi
    fi

    echo "$validation_result"
}

# Validate backend/model availability
# Usage: validate_backend <backend_type> <provider> <model>
validate_backend() {
    local backend_type="$1"
    local provider="$2"
    local model="$3"

    local validation_result='{"valid": true, "issues": []}'

    # Check OpenCode configuration
    local config_file="$HOME/.config/opencode/opencode.json"

    if [[ ! -f "$config_file" ]]; then
        validation_result=$(echo "$validation_result" | jq \
            '.valid = false | .issues += ["OpenCode config not found"]')
        echo "$validation_result"
        return 1
    fi

    # Check if provider is configured
    local provider_configured
    provider_configured=$(jq --arg provider "$provider" \
        'has("providers") and (.providers | has($provider))' \
        "$config_file")

    if [[ "$provider_configured" != "true" ]]; then
        validation_result=$(echo "$validation_result" | jq --arg prov "$provider" \
            '.valid = false | .issues += ["Provider not configured: \($prov)"]')
    fi

    # Check if model is available (basic check - just verify it's in config)
    if [[ "$provider_configured" == "true" ]]; then
        local model_available
        model_available=$(jq --arg provider "$provider" --arg model "$model" \
            '.providers[$provider].models | has($model)' \
            "$config_file" 2>/dev/null || echo "false")

        if [[ "$model_available" != "true" ]]; then
            validation_result=$(echo "$validation_result" | jq --arg model "$model" \
                '.issues += ["Model may not be available: \($model) (not in config)"]')
        fi
    fi

    echo "$validation_result"
}

# Validate dependencies
# Usage: validate_dependencies <project_dir>
validate_dependencies() {
    local project_dir="$1"

    local validation_result='{"valid": true, "issues": []}'

    cd "$project_dir" || {
        echo '{"valid": false, "issues": ["Cannot access project directory"]}'
        return 1
    }

    # Check for common dependency files and try to validate
    if [[ -f "package.json" ]]; then
        if [[ ! -d "node_modules" ]]; then
            validation_result=$(echo "$validation_result" | jq \
                '.issues += ["Node dependencies not installed (run npm install)"]')
        fi
    fi

    if [[ -f "requirements.txt" ]]; then
        # Just note it exists - actual validation would require venv
        validation_result=$(echo "$validation_result" | jq \
            '.issues += ["Python requirements.txt present (may need pip install)"]')
    fi

    if [[ -f "Cargo.toml" ]]; then
        if [[ ! -d "target" ]]; then
            validation_result=$(echo "$validation_result" | jq \
                '.issues += ["Rust project not built (run cargo build)"]')
        fi
    fi

    echo "$validation_result"
}

# Full validation combining all checks
# Usage: validate_full <project_dir> <commit_sha> <transfer_spec_json>
validate_full() {
    local project_dir="$1"
    local commit_sha="$2"
    local transfer_spec="${3:-}"

    local required_tools
    local hardware_reqs
    local backend_type
    local provider
    local model

    required_tools=$(echo "$transfer_spec" | jq -r '.required_tools // []')
    hardware_reqs=$(echo "$transfer_spec" | jq -r '.hardware_requirements // {}')
    backend_type=$(echo "$transfer_spec" | jq -r '.backend_type // "api"')
    provider=$(echo "$transfer_spec" | jq -r '.provider // "anthropic"')
    model=$(echo "$transfer_spec" | jq -r '.model // "claude-opus-5-5"')

    # Run all validations
    local target_valid
    local backend_valid
    local deps_valid

    target_valid=$(validate_target "$project_dir" "$commit_sha" "$required_tools" "$hardware_reqs")
    backend_valid=$(validate_backend "$backend_type" "$provider" "$model")
    deps_valid=$(validate_dependencies "$project_dir")

    # Combine results
    local all_issues
    all_issues=$(jq -s '
        {
            target: .[0],
            backend: .[1],
            dependencies: .[2],
            valid: (.[0].valid and .[1].valid and .[2].valid),
            all_issues: (.[0].issues + .[1].issues + .[2].issues)
        }
    ' <(echo "$target_valid") <(echo "$backend_valid") <(echo "$deps_valid"))

    echo "$all_issues"
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        target) shift; validate_target "$@" ;;
        backend) shift; validate_backend "$@" ;;
        dependencies) shift; validate_dependencies "$@" ;;
        full) shift; validate_full "$@" ;;
        *)
            echo "Usage: $0 {target|backend|dependencies|full} [args]" >&2
            exit 1
            ;;
    esac
fi
