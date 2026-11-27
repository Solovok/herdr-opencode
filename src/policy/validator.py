"""Policy validation - enforces rules on Router recommendations."""

from typing import List, Optional, Dict, Any

from .rules import PolicyRules, PolicyViolation, ToolPermission


class PolicyValidator:
    """Validates Router recommendations and tool requests against policy.

    Policy Engine is STRONGER than Router recommendations.
    If policy denies, the choice is rejected regardless of Router score.
    """

    def __init__(self, rules: PolicyRules):
        """Initialize with policy rules."""
        self.rules = rules

    def validate_model_selection(
        self,
        provider_id: str,
        account_id: str,
        backend_id: str,
        model_id: str,
        estimated_cost: Optional[float] = None,
        is_backend_switch: bool = False
    ) -> List[PolicyViolation]:
        """Validate a model/backend selection against policy.

        Args:
            provider_id: Provider identifier
            account_id: Account identifier
            backend_id: Backend identifier
            model_id: Model identifier
            estimated_cost: Estimated cost per request (if known)
            is_backend_switch: Whether this is a switch from current backend

        Returns:
            List of violations (empty if valid)
        """
        violations = []

        # Check backend switch
        if is_backend_switch and not self.rules.allow_backend_switch:
            violations.append(PolicyViolation(
                rule="allow_backend_switch",
                message="Backend switch not allowed by policy. Current backend must be kept.",
                severity="error"
            ))
            # This is fatal, return immediately
            return violations

        # Check provider whitelist
        if self.rules.allowed_providers and provider_id not in self.rules.allowed_providers:
            violations.append(PolicyViolation(
                rule="allowed_providers",
                message=f"Provider '{provider_id}' not in whitelist: {self.rules.allowed_providers}",
                severity="error"
            ))

        # Check account whitelist
        if self.rules.allowed_accounts and account_id not in self.rules.allowed_accounts:
            violations.append(PolicyViolation(
                rule="allowed_accounts",
                message=f"Account '{account_id}' not in whitelist: {self.rules.allowed_accounts}",
                severity="error"
            ))

        # Check backend whitelist
        if self.rules.allowed_backends and backend_id not in self.rules.allowed_backends:
            violations.append(PolicyViolation(
                rule="allowed_backends",
                message=f"Backend '{backend_id}' not in whitelist: {self.rules.allowed_backends}",
                severity="error"
            ))

        # Check model whitelist
        if self.rules.allowed_models and model_id not in self.rules.allowed_models:
            violations.append(PolicyViolation(
                rule="allowed_models",
                message=f"Model '{model_id}' not in whitelist: {self.rules.allowed_models}",
                severity="error"
            ))

        # Check per-request budget
        if estimated_cost is not None and self.rules.max_cost_per_request:
            if estimated_cost > self.rules.max_cost_per_request:
                violations.append(PolicyViolation(
                    rule="max_cost_per_request",
                    message=f"Estimated cost ${estimated_cost:.4f} exceeds limit ${self.rules.max_cost_per_request:.4f}",
                    severity="error"
                ))

        # Check session budget
        if estimated_cost is not None and self.rules.max_cost_per_session:
            projected_total = self.rules.current_session_cost + estimated_cost
            if projected_total > self.rules.max_cost_per_session:
                violations.append(PolicyViolation(
                    rule="max_cost_per_session",
                    message=(
                        f"Session cost ${self.rules.current_session_cost:.4f} + ${estimated_cost:.4f} "
                        f"would exceed limit ${self.rules.max_cost_per_session:.4f}"
                    ),
                    severity="error"
                ))

        # Treat unknown budget as conservative (warning, not error)
        if estimated_cost is None and self.rules.max_cost_per_request:
            violations.append(PolicyViolation(
                rule="max_cost_per_request",
                message="Cost unknown - cannot verify budget compliance",
                severity="warning"
            ))

        return violations

    def validate_tool_request(
        self,
        tool_name: str,
        operation_type: Optional[str] = None,
        target_path: Optional[str] = None,
        is_production: bool = False,
        is_destructive: bool = False
    ) -> Dict[str, Any]:
        """Validate a tool usage request.

        Args:
            tool_name: Name of the tool being requested
            operation_type: Type of operation (read/write/delete)
            target_path: Target file/directory path
            is_production: Whether this affects production
            is_destructive: Whether this is a destructive operation

        Returns:
            Dict with keys:
                - allowed: bool
                - requires_confirmation: bool
                - violations: List[PolicyViolation]
                - warning_message: Optional[str]
        """
        violations = []

        # Get permission for this tool
        permission = self.rules.tool_permissions.get(
            tool_name,
            self.rules.default_tool_permission
        )

        # Check for DENY
        if permission == ToolPermission.DENY:
            violations.append(PolicyViolation(
                rule="tool_permissions",
                message=f"Tool '{tool_name}' is denied by policy",
                severity="error"
            ))
            return {
                "allowed": False,
                "requires_confirmation": False,
                "violations": violations,
                "warning_message": None
            }

        # Build warning message for confirmation
        warning_message = None
        requires_confirmation = (permission == ToolPermission.CONFIRM)

        if is_production:
            requires_confirmation = True
            warning_message = f"⚠️  PRODUCTION operation: {tool_name}"

        if is_destructive:
            requires_confirmation = True
            if warning_message:
                warning_message += " | DESTRUCTIVE"
            else:
                warning_message = f"⚠️  DESTRUCTIVE operation: {tool_name}"

        # Privacy checks
        if self.rules.forbid_data_upload and tool_name in ["upload", "publish", "send"]:
            violations.append(PolicyViolation(
                rule="forbid_data_upload",
                message=f"Data upload forbidden by policy, but '{tool_name}' requested",
                severity="error"
            ))
            return {
                "allowed": False,
                "requires_confirmation": False,
                "violations": violations,
                "warning_message": None
            }

        return {
            "allowed": True,
            "requires_confirmation": requires_confirmation,
            "violations": violations,
            "warning_message": warning_message
        }

    def check_model_switch(
        self,
        current_model_id: str,
        new_model_id: str,
        current_backend_id: str,
        new_backend_id: str
    ) -> List[PolicyViolation]:
        """Check if model switch is allowed within session.

        Model switch is allowed only if:
        1. Both models are in session whitelist
        2. Backend stays the same (billing scope unchanged)
        3. Not during active tool call (checked by caller)

        Args:
            current_model_id: Current model
            new_model_id: Requested new model
            current_backend_id: Current backend
            new_backend_id: Requested new backend

        Returns:
            List of violations (empty if valid)
        """
        violations = []

        # Check backend change
        if current_backend_id != new_backend_id:
            violations.append(PolicyViolation(
                rule="model_switch_backend",
                message=(
                    f"Model switch cannot change backend "
                    f"({current_backend_id} → {new_backend_id}). "
                    f"Start a new session instead."
                ),
                severity="error"
            ))

        # Check both models in whitelist
        if self.rules.allowed_models:
            if current_model_id not in self.rules.allowed_models:
                violations.append(PolicyViolation(
                    rule="allowed_models",
                    message=f"Current model '{current_model_id}' not in whitelist",
                    severity="error"
                ))
            if new_model_id not in self.rules.allowed_models:
                violations.append(PolicyViolation(
                    rule="allowed_models",
                    message=f"New model '{new_model_id}' not in whitelist",
                    severity="error"
                ))

        return violations
