"""Tests for policy validator."""

import pytest
from src.policy.validator import PolicyValidator
from src.policy.rules import PolicyRules, PolicyViolation, ToolPermission


class TestPolicyValidator:
    """Test policy enforcement."""

    def test_allow_when_no_restrictions(self):
        """Test that everything is allowed when no restrictions set."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="api",
            model_id="claude-opus-5-5"
        )

        assert len(violations) == 0

    def test_deny_provider_not_in_whitelist(self):
        """Test that non-whitelisted provider is denied."""
        rules = PolicyRules(allowed_providers={"anthropic"})
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="openai",
            account_id="work",
            backend_id="api",
            model_id="gpt-4"
        )

        assert len(violations) == 1
        assert violations[0].rule == "allowed_providers"
        assert violations[0].severity == "error"

    def test_deny_model_not_in_whitelist(self):
        """Test that non-whitelisted model is denied."""
        rules = PolicyRules(allowed_models={"claude-opus-5-5", "claude-sonnet-5-5"})
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="api",
            model_id="claude-haiku-5-5"
        )

        assert len(violations) == 1
        assert violations[0].rule == "allowed_models"

    def test_deny_backend_switch(self):
        """Test that backend switch is denied by default."""
        rules = PolicyRules(allow_backend_switch=False)
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="subscription",
            model_id="claude-opus-5-5",
            is_backend_switch=True
        )

        assert len(violations) == 1
        assert violations[0].rule == "allow_backend_switch"
        assert "not allowed" in violations[0].message.lower()

    def test_deny_cost_exceeds_per_request_limit(self):
        """Test that requests exceeding per-request budget are denied."""
        rules = PolicyRules(max_cost_per_request=0.01)
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="api",
            model_id="claude-opus-5-5",
            estimated_cost=0.05
        )

        assert len(violations) == 1
        assert violations[0].rule == "max_cost_per_request"

    def test_deny_cost_exceeds_session_limit(self):
        """Test that requests exceeding session budget are denied."""
        rules = PolicyRules(
            max_cost_per_session=1.0,
            current_session_cost=0.95
        )
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="api",
            model_id="claude-opus-5-5",
            estimated_cost=0.10  # Would exceed 1.0
        )

        assert len(violations) == 1
        assert violations[0].rule == "max_cost_per_session"

    def test_warn_unknown_cost(self):
        """Test that unknown costs produce warning, not error."""
        rules = PolicyRules(max_cost_per_request=0.01)
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="anthropic",
            account_id="personal",
            backend_id="api",
            model_id="claude-opus-5-5",
            estimated_cost=None  # Unknown
        )

        assert len(violations) == 1
        assert violations[0].severity == "warning"
        assert "unknown" in violations[0].message.lower()

    def test_tool_read_allowed_by_default(self):
        """Test that read tools are allowed by default."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request("read")

        assert result["allowed"] is True
        assert result["requires_confirmation"] is False
        assert len(result["violations"]) == 0

    def test_tool_write_requires_confirmation(self):
        """Test that write tools require confirmation."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request("write")

        assert result["allowed"] is True
        assert result["requires_confirmation"] is True

    def test_tool_denied_explicitly(self):
        """Test that explicitly denied tools are blocked."""
        rules = PolicyRules(tool_permissions={"dangerous_tool": ToolPermission.DENY})
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request("dangerous_tool")

        assert result["allowed"] is False
        assert len(result["violations"]) == 1

    def test_production_requires_confirmation(self):
        """Test that production operations require confirmation."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request(
            "execute",
            is_production=True
        )

        assert result["allowed"] is True
        assert result["requires_confirmation"] is True
        assert "PRODUCTION" in result["warning_message"]

    def test_destructive_requires_confirmation(self):
        """Test that destructive operations require confirmation."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request(
            "delete",
            is_destructive=True
        )

        assert result["allowed"] is True
        assert result["requires_confirmation"] is True
        assert "DESTRUCTIVE" in result["warning_message"]

    def test_forbid_data_upload(self):
        """Test that data upload can be forbidden."""
        rules = PolicyRules(forbid_data_upload=True)
        validator = PolicyValidator(rules)

        result = validator.validate_tool_request("publish")

        assert result["allowed"] is False
        assert len(result["violations"]) == 1
        assert "upload forbidden" in result["violations"][0].message.lower()

    def test_model_switch_deny_backend_change(self):
        """Test that model switch cannot change backend."""
        rules = PolicyRules()
        validator = PolicyValidator(rules)

        violations = validator.check_model_switch(
            current_model_id="claude-opus-5-5",
            new_model_id="claude-sonnet-5-5",
            current_backend_id="api",
            new_backend_id="subscription"  # Different!
        )

        assert len(violations) == 1
        assert "backend" in violations[0].message.lower()

    def test_model_switch_check_whitelist(self):
        """Test that model switch checks both models in whitelist."""
        rules = PolicyRules(allowed_models={"claude-opus-5-5"})
        validator = PolicyValidator(rules)

        violations = validator.check_model_switch(
            current_model_id="claude-opus-5-5",
            new_model_id="claude-sonnet-5-5",  # Not in whitelist
            current_backend_id="api",
            new_backend_id="api"
        )

        assert len(violations) == 1
        assert "whitelist" in violations[0].message.lower()

    def test_multiple_violations(self):
        """Test that multiple violations are all reported."""
        rules = PolicyRules(
            allowed_providers={"anthropic"},
            allowed_models={"claude-opus-5-5"},
            max_cost_per_request=0.01
        )
        validator = PolicyValidator(rules)

        violations = validator.validate_model_selection(
            provider_id="openai",  # Wrong provider
            account_id="work",
            backend_id="api",
            model_id="gpt-4",  # Wrong model
            estimated_cost=0.10  # Too expensive
        )

        assert len(violations) == 3
        rules_violated = {v.rule for v in violations}
        assert "allowed_providers" in rules_violated
        assert "allowed_models" in rules_violated
        assert "max_cost_per_request" in rules_violated
