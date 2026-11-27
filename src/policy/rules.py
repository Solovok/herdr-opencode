"""Policy rules and configuration."""

from typing import List, Dict, Any, Optional, Set
from dataclasses import dataclass
from enum import Enum


class ToolPermission(str, Enum):
    """Tool permission levels."""
    ALLOW = "allow"
    CONFIRM = "confirm"  # Require user confirmation
    DENY = "deny"


@dataclass
class PolicyViolation:
    """Represents a policy violation."""
    rule: str
    message: str
    severity: str = "error"  # "error" or "warning"


@dataclass
class PolicyRules:
    """Policy rules for a session.

    These rules are ENFORCED, not recommendations.
    Router recommendations must pass these checks.
    """

    # Model/Backend restrictions
    allowed_providers: Optional[Set[str]] = None  # None = all allowed
    allowed_accounts: Optional[Set[str]] = None
    allowed_backends: Optional[Set[str]] = None
    allowed_models: Optional[Set[str]] = None

    # Backend switching
    allow_backend_switch: bool = False  # Critical: default DENY

    # Budget and quotas
    max_cost_per_request: Optional[float] = None
    max_cost_per_session: Optional[float] = None
    current_session_cost: float = 0.0

    # Tool permissions (tool_name → permission level)
    tool_permissions: Dict[str, ToolPermission] = None

    # Default tool permission for unknown tools
    default_tool_permission: ToolPermission = ToolPermission.CONFIRM

    # Privacy and execution
    require_local_execution: bool = False
    forbid_data_upload: bool = False

    # Metadata
    policy_version: str = "1.0"

    def __post_init__(self):
        """Initialize empty collections."""
        if self.tool_permissions is None:
            self.tool_permissions = self._default_tool_permissions()

    @staticmethod
    def _default_tool_permissions() -> Dict[str, ToolPermission]:
        """Default tool permissions matching spec.

        Read-only operations: ALLOW
        Write operations: CONFIRM
        Dangerous operations: CONFIRM (with strong warnings)
        """
        return {
            # Read-only: allowed by default
            "read": ToolPermission.ALLOW,
            "list": ToolPermission.ALLOW,
            "search": ToolPermission.ALLOW,
            "grep": ToolPermission.ALLOW,
            "find": ToolPermission.ALLOW,
            "cat": ToolPermission.ALLOW,
            "ls": ToolPermission.ALLOW,
            "git_status": ToolPermission.ALLOW,
            "git_log": ToolPermission.ALLOW,
            "git_diff": ToolPermission.ALLOW,

            # Write: require confirmation
            "write": ToolPermission.CONFIRM,
            "edit": ToolPermission.CONFIRM,
            "delete": ToolPermission.CONFIRM,
            "rm": ToolPermission.CONFIRM,
            "git_commit": ToolPermission.CONFIRM,
            "git_push": ToolPermission.CONFIRM,

            # Dangerous: require confirmation
            "publish_artifacts": ToolPermission.CONFIRM,
            "flash_firmware": ToolPermission.CONFIRM,
            "execute_production": ToolPermission.CONFIRM,
            "delete_database": ToolPermission.CONFIRM,
        }

    @classmethod
    def from_session(cls, session_config: Dict[str, Any]) -> "PolicyRules":
        """Build PolicyRules from session configuration.

        Args:
            session_config: Dict with keys like:
                - whitelists: {providers: [...], accounts: [...], models: [...]}
                - budgets: {max_per_request: float, max_per_session: float}
                - tool_permissions: {tool_name: "allow"|"confirm"|"deny"}
                - privacy: {require_local: bool, forbid_upload: bool}
        """
        whitelists = session_config.get("whitelists", )
        budgets = session_config.get("budgets", {})
        privacy = session_config.get("privacy", {})

        return cls(
            allowed_providers=set(whitelists.get("providers", [])) or None,
            allowed_accounts=set(whitelists.get("accounts", [])) or None,
            allowed_backends=set(whitelists.get("backends", [])) or None,
            allowed_models=set(whitelists.get("models", [])) or None,
            allow_backend_switch=session_config.get("allow_backend_switch", False),
            max_cost_per_request=budgets.get("max_per_request"),
            max_cost_per_session=budgets.get("max_per_session"),
            current_session_cost=budgets.get("current_cost", 0.0),
            tool_permissions=session_config.get("tool_permissions", {}),
            require_local_execution=privacy.get("require_local", False),
            forbid_data_upload=privacy.get("forbid_upload", False),
            policy_version=session_config.get("policy_version", "1.0")
        )
