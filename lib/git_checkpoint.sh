#!/usr/bin/env bash
# Git checkpoint helper for session transfer

set -euo pipefail

# Create a checkpoint commit before session transfer
# Usage: git_checkpoint <project_dir> [message]
git_checkpoint() {
    local project_dir="$1"
    local message="${2:-Session checkpoint}"

    cd "$project_dir" || {
        echo "ERROR: Cannot access project directory: $project_dir" >&2
        return 1
    }

    # Check if we're in a git repo
    if ! git rev-parse --git-dir > /dev/null 2>&1; then
        echo "ERROR: Not a git repository: $project_dir" >&2
        return 1
    fi

    # Check for changes
    if git diff --quiet && git diff --cached --quiet; then
        echo "No changes to commit"
        git rev-parse HEAD
        return 0
    fi

    # Stage all changes
    git add -A

    # Create checkpoint commit
    git commit -m "$message" > /dev/null

    # Return the commit SHA
    git rev-parse HEAD
}

# Push checkpoint to remote
# Usage: git_checkpoint_push <project_dir> [remote] [branch]
git_checkpoint_push() {
    local project_dir="$1"
    local remote="${2:-origin}"
    local branch="${3:-$(git -C "$project_dir" branch --show-current)}"

    cd "$project_dir" || {
        echo "ERROR: Cannot access project directory: $project_dir" >&2
        return 1
    }

    # Check if remote exists
    if ! git remote get-url "$remote" > /dev/null 2>&1; then
        echo "ERROR: Remote '$remote' not found" >&2
        return 1
    fi

    # Push
    git push "$remote" "$branch" 2>&1
}

# Get current commit SHA
# Usage: git_get_sha <project_dir>
git_get_sha() {
    local project_dir="$1"

    git -C "$project_dir" rev-parse HEAD 2>/dev/null || {
        echo "ERROR: Cannot get commit SHA" >&2
        return 1
    }
}

# Check if working directory is clean
# Usage: git_is_clean <project_dir>
git_is_clean() {
    local project_dir="$1"

    cd "$project_dir" || return 1

    git diff --quiet && git diff --cached --quiet
}

# Get branch name
# Usage: git_get_branch <project_dir>
git_get_branch() {
    local project_dir="$1"

    git -C "$project_dir" branch --show-current 2>/dev/null || {
        echo "ERROR: Cannot get branch name" >&2
        return 1
    }
}

# Verify commit exists (for target validation)
# Usage: git_verify_commit <project_dir> <commit_sha>
git_verify_commit() {
    local project_dir="$1"
    local commit_sha="$2"

    git -C "$project_dir" cat-file -e "${commit_sha}^{commit}" 2>/dev/null
}

# Checkout specific commit
# Usage: git_checkout <project_dir> <commit_sha>
git_checkout() {
    local project_dir="$1"
    local commit_sha="$2"

    cd "$project_dir" || {
        echo "ERROR: Cannot access project directory: $project_dir" >&2
        return 1
    }

    # Fetch first to make sure we have the commit
    if git remote get-url origin > /dev/null 2>&1; then
        git fetch origin
    fi

    # Verify commit exists
    if ! git_verify_commit "$project_dir" "$commit_sha"; then
        echo "ERROR: Commit not found: $commit_sha" >&2
        return 1
    fi

    # Checkout
    git checkout "$commit_sha" 2>&1
}

# Get dirty status info
# Usage: git_status_summary <project_dir>
git_status_summary() {
    local project_dir="$1"

    cd "$project_dir" || return 1

    local modified
    local untracked
    local staged

    modified=$(git diff --name-only | wc -l)
    staged=$(git diff --cached --name-only | wc -l)
    untracked=$(git ls-files --others --exclude-standard | wc -l)

    jq -n \
        --argjson modified "$modified" \
        --argjson staged "$staged" \
        --argjson untracked "$untracked" \
        '{
            modified: $modified,
            staged: $staged,
            untracked: $untracked,
            clean: (($modified + $staged + $untracked) == 0)
        }'
}

# Main dispatch
if [[ "${BASH_SOURCE[0]}" == "${0}" ]] 2>/dev/null; then
    case "${1:-}" in
        checkpoint) shift; git_checkpoint "$@" ;;
        push) shift; git_checkpoint_push "$@" ;;
        get-sha) shift; git_get_sha "$@" ;;
        is-clean) shift; git_is_clean "$@" ;;
        get-branch) shift; git_get_branch "$@" ;;
        verify-commit) shift; git_verify_commit "$@" ;;
        checkout) shift; git_checkout "$@" ;;
        status-summary) shift; git_status_summary "$@" ;;
        *)
            echo "Usage: $0 {checkpoint|push|get-sha|is-clean|get-branch|verify-commit|checkout|status-summary} [args]" >&2
            exit 1
            ;;
    esac
fi
