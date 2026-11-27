"""Tests for model ranker."""

import pytest
from src.router.model_ranker import ModelRanker, QualityTier, ModelCandidate
from src.router.task_classifier import TaskClass


class TestModelRanker:
    """Test model ranking logic."""

    def setup_method(self):
        """Setup for each test."""
        self.ranker = ModelRanker()

    def test_flagship_for_architecture(self):
        """Test that architecture tasks prefer flagship models."""
        available = [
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
                "model_id": "claude-haiku-5-5",
                "is_available": True,
                "estimated_cost": 0.001,
                "estimated_latency": 0.5
            }
        ]

        result = self.ranker.rank(TaskClass.ARCHITECTURE, available)

        assert result.recommended is not None
        assert result.recommended.model_id == "claude-opus-5-5"
        assert result.recommended.quality_tier == QualityTier.FLAGSHIP

    def test_fast_for_small_change(self):
        """Test that small changes prefer fast models."""
        available = [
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
                "model_id": "claude-haiku-5-5",
                "is_available": True,
                "estimated_cost": 0.001,
                "estimated_latency": 0.5
            }
        ]

        result = self.ranker.rank(TaskClass.SMALL_CHANGE, available)

        assert result.recommended is not None
        assert result.recommended.model_id == "claude-haiku-5-5"
        assert result.recommended.quality_tier == QualityTier.FAST

    def test_exclude_unavailable(self):
        """Test that unavailable models are excluded."""
        available = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-opus-5-5",
                "is_available": False,
                "estimated_cost": 0.05
            }
        ]

        result = self.ranker.rank(TaskClass.ARCHITECTURE, available)

        assert result.recommended is None
        assert len(result.candidates) == 1
        assert result.candidates[0].excluded_reason == "Model not available"

    def test_cost_limit(self):
        """Test that models exceeding cost limit are excluded."""
        available = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-opus-5-5",
                "is_available": True,
                "estimated_cost": 0.10
            }
        ]

        user_prefs = {"max_cost_per_request": 0.05}
        result = self.ranker.rank(TaskClass.ARCHITECTURE, available, user_prefs)

        assert result.recommended is None
        assert len(result.candidates) == 1
        assert "exceeds limit" in result.candidates[0].excluded_reason

    def test_latency_limit(self):
        """Test that models exceeding latency limit are excluded."""
        available = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-opus-5-5",
                "is_available": True,
                "estimated_latency": 5.0
            }
        ]

        user_prefs = {"max_latency": 3.0}
        result = self.ranker.rank(TaskClass.SMALL_CHANGE, available, user_prefs)

        assert result.recommended is None
        assert "exceeds limit" in result.candidates[0].excluded_reason

    def test_quality_tier_detection(self):
        """Test quality tier detection for various models."""
        assert self.ranker._get_quality_tier("claude-opus-5-5") == QualityTier.FLAGSHIP
        assert self.ranker._get_quality_tier("claude-sonnet-4") == QualityTier.BALANCED
        assert self.ranker._get_quality_tier("claude-haiku-5-5") == QualityTier.FAST
        assert self.ranker._get_quality_tier("gpt-4") == QualityTier.FLAGSHIP
        assert self.ranker._get_quality_tier("gpt-3.5-turbo") == QualityTier.FAST
        assert self.ranker._get_quality_tier("ollama") == QualityTier.LOCAL

    def test_adjacent_tier_fallback(self):
        """Test that adjacent tiers get some score."""
        available = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-sonnet-5-5",  # Balanced, not flagship
                "is_available": True,
                "estimated_cost": 0.01
            }
        ]

        # Architecture prefers flagship, but sonnet (balanced) is adjacent
        result = self.ranker.rank(TaskClass.ARCHITECTURE, available)

        assert result.recommended is not None
        assert result.recommended.model_id == "claude-sonnet-5-5"
        assert "Adjacent" in result.recommended.selection_reason

    def test_reproducibility(self):
        """Test that same inputs produce same ranking."""
        available = [
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-opus-5-5",
                "is_available": True,
                "estimated_cost": 0.05
            },
            {
                "provider_id": "anthropic",
                "account_id": "personal",
                "backend_id": "api",
                "model_id": "claude-haiku-5-5",
                "is_available": True,
                "estimated_cost": 0.001
            }
        ]

        result1 = self.ranker.rank(TaskClass.DEBUGGING, available)
        result2 = self.ranker.rank(TaskClass.DEBUGGING, available)

        assert result1.recommended.model_id == result2.recommended.model_id
