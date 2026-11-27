"""Model ranking and recommendation."""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from enum import Enum

from .task_classifier import TaskClass


class QualityTier(str, Enum):
    """Model quality tiers."""
    FLAGSHIP = "flagship"  # Opus, GPT-4, etc.
    BALANCED = "balanced"  # Sonnet, GPT-4-turbo
    FAST = "fast"          # Haiku, GPT-3.5-turbo
    LOCAL = "local"        # Self-hosted models


@dataclass
class ModelCandidate:
    """A model/backend candidate for recommendation."""
    provider_id: str
    account_id: str
    backend_id: str
    model_id: str

    quality_tier: QualityTier
    estimated_cost: Optional[float]  # USD per request
    estimated_latency: Optional[float]  # seconds

    # Why this candidate was selected/rejected
    selection_reason: str
    excluded_reason: Optional[str] = None


@dataclass
class RankingResult:
    """Result of model ranking."""
    recommended: Optional[ModelCandidate]
    candidates: List[ModelCandidate]  # All considered, ranked by score
    reasoning: str


class ModelRanker:
    """Ranks available models by quality, cost, and latency.

    Does NOT enforce policy - only makes recommendations.
    Policy Engine validates the final choice.
    """

    # Task class → preferred quality tier mapping
    TASK_QUALITY_MAP = {
        TaskClass.SMALL_CHANGE: QualityTier.FAST,
        TaskClass.CODE_REVIEW: QualityTier.BALANCED,
        TaskClass.DEBUGGING: QualityTier.BALANCED,
        TaskClass.LARGE_IMPLEMENTATION: QualityTier.FLAGSHIP,
        TaskClass.ARCHITECTURE: QualityTier.FLAGSHIP,
        TaskClass.HARDWARE_IN_LOOP: QualityTier.BALANCED,
        TaskClass.DOCUMENTATION: QualityTier.FAST,
        TaskClass.UNKNOWN: QualityTier.BALANCED,
    }

    # Model ID → quality tier (simplified for v1)
    MODEL_QUALITY = {
        # Anthropic
        "claude-opus-5-5": QualityTier.FLAGSHIP,
        "claude-opus-4": QualityTier.FLAGSHIP,
        "claude-sonnet-5-5": QualityTier.BALANCED,
        "claude-sonnet-4": QualityTier.BALANCED,
        "claude-haiku-5-5": QualityTier.FAST,

        # OpenAI
        "gpt-4": QualityTier.FLAGSHIP,
        "gpt-4-turbo": QualityTier.BALANCED,
        "gpt-3.5-turbo": QualityTier.FAST,

        # Local/other
        "ollama": QualityTier.LOCAL,
    }

    def rank(
        self,
        task_class: TaskClass,
        available_models: List[Dict[str, Any]],
        user_preferences: Optional[Dict[str, Any]] = None
    ) -> RankingResult:
        """Rank available models for given task.

        Args:
            task_class: Classified task type
            available_models: List of dicts with keys:
                - provider_id, account_id, backend_id, model_id
                - is_available: bool
                - estimated_cost: Optional[float]
                - estimated_latency: Optional[float]
            user_preferences: Optional preferences like:
                - prefer_cost_over_quality: bool
                - max_cost_per_request: float
                - max_latency: float

        Returns:
            RankingResult with recommendation and all candidates
        """
        candidates: List[ModelCandidate] = []
        preferred_tier = self.TASK_QUALITY_MAP.get(task_class, QualityTier.BALANCED)

        # Build candidates
        for model_info in available_models:
            model_id = model_info["model_id"]
            quality_tier = self._get_quality_tier(model_id)

            candidate = ModelCandidate(
                provider_id=model_info["provider_id"],
                account_id=model_info["account_id"],
                backend_id=model_info["backend_id"],
                model_id=model_id,
                quality_tier=quality_tier,
                estimated_cost=model_info.get("estimated_cost"),
                estimated_latency=model_info.get("estimated_latency"),
                selection_reason=""
            )

            # Check availability
            if not model_info.get("is_available", False):
                candidate.excluded_reason = "Model not available"
                candidates.append(candidate)
                continue

            # Check user preferences
            if user_preferences:
                max_cost = user_preferences.get("max_cost_per_request")
                if max_cost and candidate.estimated_cost and candidate.estimated_cost > max_cost:
                    candidate.excluded_reason = f"Cost ${candidate.estimated_cost:.4f} exceeds limit ${max_cost:.4f}"
                    candidates.append(candidate)
                    continue

                max_latency = user_preferences.get("max_latency")
                if max_latency and candidate.estimated_latency and candidate.estimated_latency > max_latency:
                    candidate.excluded_reason = f"Latency {candidate.estimated_latency:.1f}s exceeds limit {max_latency:.1f}s"
                    candidates.append(candidate)
                    continue

            candidates.append(candidate)

        # Score and rank
        valid_candidates = [c for c in candidates if not c.excluded_reason]

        if not valid_candidates:
            return RankingResult(
                recommended=None,
                candidates=candidates,
                reasoning=f"No valid candidates for {task_class.value}. All excluded."
            )

        # Score by quality match, cost, and latency
        for candidate in valid_candidates:
            score = 0.0

            # Quality match: +3 for exact, +1 for adjacent tier
            if candidate.quality_tier == preferred_tier:
                score += 3.0
                candidate.selection_reason = f"Matches preferred tier {preferred_tier.value}"
            elif self._is_adjacent_tier(candidate.quality_tier, preferred_tier):
                score += 1.0
                candidate.selection_reason = f"Adjacent to preferred tier {preferred_tier.value}"

            # Cost: prefer lower (if known)
            if candidate.estimated_cost:
                score -= candidate.estimated_cost * 10  # Weight cost

            # Latency: prefer lower (if known)
            if candidate.estimated_latency:
                score -= candidate.estimated_latency * 0.5

            candidate._score = score  # Store for sorting

        # Sort by score (highest first)
        valid_candidates.sort(key=lambda c: getattr(c, '_score', 0.0), reverse=True)

        recommended = valid_candidates[0]
        reasoning = (
            f"Task: {task_class.value} → preferred tier: {preferred_tier.value}. "
            f"Recommended: {recommended.model_id} ({recommended.quality_tier.value}). "
            f"{recommended.selection_reason}"
        )

        return RankingResult(
            recommended=recommended,
            candidates=valid_candidates + [c for c in candidates if c.excluded_reason],
            reasoning=reasoning
        )

    def _get_quality_tier(self, model_id: str) -> QualityTier:
        """Map model ID to quality tier."""
        # Exact match
        if model_id in self.MODEL_QUALITY:
            return self.MODEL_QUALITY[model_id]

        # Pattern matching for unknown models
        model_lower = model_id.lower()
        if any(x in model_lower for x in ["opus", "gpt-4"]):
            return QualityTier.FLAGSHIP
        if any(x in model_lower for x in ["sonnet", "turbo"]):
            return QualityTier.BALANCED
        if any(x in model_lower for x in ["haiku", "3.5", "mini"]):
            return QualityTier.FAST
        if any(x in model_lower for x in ["ollama", "local"]):
            return QualityTier.LOCAL

        # Default
        return QualityTier.BALANCED

    def _is_adjacent_tier(self, tier1: QualityTier, tier2: QualityTier) -> bool:
        """Check if two quality tiers are adjacent."""
        order = [QualityTier.LOCAL, QualityTier.FAST, QualityTier.BALANCED, QualityTier.FLAGSHIP]
        try:
            idx1 = order.index(tier1)
            idx2 = order.index(tier2)
            return abs(idx1 - idx2) == 1
        except ValueError:
            return False
