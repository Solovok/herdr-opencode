"""Integration tests for Router + Policy Engine flow."""

import pytest
from src.orchestrator.app.services.routing_service import RoutingService
from src.policy.rules import PolicyRules


class TestRoutingFlow:
    """Test complete routing flow: classify → rank → enforce."""

    def setup_method(self):
        """Setup for each test."""
        self.routing_service = RoutingService()

        # Sample available models
        self.available_models = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-opus-5-5",
                "is_available": True,
                "estimated_cost": 0.05,
                "estimated_latency": 2.0
            },
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-sonnet-5-5",
                "is_available": True,
                "estimated_cost": 0.01,
                "estimated_latency": 1.0
            },
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-haiku-5-5",
                "is_available": True,
                "estimated_cost": 0.001,
                "estimated_latency": 0.5
            }
        ]

    def test_architecture_task_selects_flagship(self):
        """Test that architecture tasks select flagship model."""
        decision = self.routing_service.make_routing_decision(
            user_prompt="Design the microservices architecture",
            available_models=self.available_models
        )

        assert decision.allowed is True
        assert decision.model_id == "claude-opus-5-5"
        assert "architecture" in decision.reasoning.lower()

    def test_small_change_selects_fast(self):
        """Test that small changes select fast model."""
        decision = self.routing_service.make_routing_decision(
            user_prompt="Fix typo in comment",
            diff_stats={"files_changed": 1, "lines_added": 1, "lines_deleted": 1},
            available_models=self.available_models
        )

        assert decision.allowed is True
        assert decision.model_id == "claude-haiku-5-5"

    def test_policy_denies_expensive_model(self):
        """Test that policy can deny expensive models."""
        policy = PolicyRules(max_cost_per_request=0.02)

        decision = self.routing_service.make_routing_decision(
            user_prompt="Design the system architecture",
            available_models=self.available_models,
            policy_rules=policy
        )

        # Opus would be recommended but denied by policy
        # Should fall back or deny
        assert decision.allowed is False or decision.model_id != "claude-opus-5-5"

    def test_policy_enforces_model_whitelist(self):
        """Test that policy enforces model whitelist."""
        policy = PolicyRules(allowed_models={"claude-haiku-5-5"})

        decision = self.routing_service.make_routing_decision(
            user_prompt="Implement OAuth flow",
            available_models=self.available_models,
            policy_rules=policy
        )

        # Large implementation would prefer flagship, but whitelist restricts
        if decision.allowed:
            assert decision.model_id == "claude-haiku-5-5"
        else:
            assert len(decision.policy_violations) > 0

    def test_backend_switch_denied_by_default(self):
        """Test that backend switch is denied by policy."""
        policy = PolicyRules(allow_backend_switch=False)

        # Current backend is "api", try to switch to "subscription"
        models_different_backend = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "subscription",
                "model_id": "claude-opus-5-5",
                "is_available": True,
                "estimated_cost": 0.00
            }
        ]

        decision = self.routing_service.make_routing_decision(
            user_prompt="Design architecture",
            available_models=models_different_backend,
            policy_rules=policy,
            current_backend_id="api"
        )

        assert decision.allowed is False
        assert any("switch" in str(v.message).lower() for v in decision.policy_violations)

    def test_no_models_available(self):
        """Test graceful handling when no models available."""
        decision = self.routing_service.make_routing_decision(
            user_prompt="Do something",
            available_models=[]
        )

        assert decision.allowed is False
        assert "no models available" in decision.reasoning.lower()

    def test_session_budget_enforcement(self):
        """Test that session budget is enforced."""
        policy = PolicyRules(
            max_cost_per_session=0.10,
            current_session_cost=0.09
        )

        decision = self.routing_service.make_routing_decision(
            user_prompt="Design architecture",
            available_models=self.available_models,
            policy_rules=policy
        )

        # Opus costs 0.05, would exceed 0.10 total
        assert decision.allowed is False or decision.estimated_cost <= 0.01

    def test_user_preferences_honored(self):
        """Test that user cost preferences are honored."""
        user_prefs = {"max_cost_per_request": 0.02}

        decision = self.routing_service.make_routing_decision(
            user_prompt="Implement feature",
            available_models=self.available_models,
            user_preferences=user_prefs
        )

        # Should not select Opus (0.05) due to user preference
        assert decision.model_id != "claude-opus-5-5"

    def test_reproducibility(self):
        """Test that same inputs produce same decision."""
        prompt = "Review authentication code"

        decision1 = self.routing_service.make_routing_decision(
            user_prompt=prompt,
            available_models=self.available_models
        )

        decision2 = self.routing_service.make_routing_decision(
            user_prompt=prompt,
            available_models=self.available_models
        )

        assert decision1.model_id == decision2.model_id
        assert decision1.task_class == decision2.task_class
