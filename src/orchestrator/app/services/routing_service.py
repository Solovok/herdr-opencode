"""Routing service - integrates Router and Policy Engine with Orchestrator."""

from typing import Dict, Any, Optional, List
from dataclasses import dataclass

from src.router import TaskClassifier, ModelRanker, TaskClass
from src.policy import PolicyRules, PolicyValidator


@dataclass
class RoutingDecision:
    """Result of routing decision."""
    provider_id: str
    account_id: str
    backend_id: str
    model_id: str

    task_class: TaskClass
    classification_confidence: float

    policy_violations: List[Any]
    allowed: bool

    reasoning: str


class RoutingService:
    """Service that coordinates Router and Policy Engine.

    Flow:
    1. TaskClassifier analyzes task → TaskClass
    2. ModelRanker recommends model → ModelCandidate
    3. PolicyValidator enforces rules → violations or approval
    """

    def __init__(self):
        """Initialize routing components."""
        self.task_classifier = TaskClassifier()
        self.model_ranker = ModelRanker()

    def make_routing_decision(
        self,
        user_prompt: Optional[str] = None,
        diff_stats: Optional[Dict[str, int]] = None,
        required_tools: Optional[List[str]] = None,
        session_history: Optional[List[str]] = None,
        available_models: Optional[List[Dict[str, Any]]] = None,
        policy_rules: Optional[PolicyRules] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        current_backend_id: Optional[str] = None,
        **kwargs
    ) -> RoutingDecision:
        """Make routing decision: classify task, rank models, enforce policy.

        Args:
            user_prompt: User's request text
            diff_stats: Diff statistics if available
            required_tools: List of tools needed
            session_history: Recent session commands
            available_models: List of available model dicts
            policy_rules: Policy rules to enforce
            user_preferences: User preferences (cost/latency limits)
            current_backend_id: Current backend (for switch detection)
            **kwargs: Additional context

        Returns:
            RoutingDecision with selected model and reasoning
        """
        # Step 1: Classify task
        classification = self.task_classifier.classify(
            user_prompt=user_prompt,
            diff_stats=diff_stats,
            required_tools=required_tools,
            session_history=session_history,
            **kwargs
        )

        task_class = classification.task_class
        confidence = classification.confidence

        # Step 2: Rank models
        if not available_models:
            # No models available - cannot route
            return RoutingDecision(
                provider_id="",
                account_id="",
                backend_id="",
                model_id="",
                task_class=task_class,
                classification_confidence=confidence,
                policy_violations=[],
                allowed=False,
                reasoning=f"Task classified as {task_class.value}, but no models available"
            )

        ranking = self.model_ranker.rank(
            task_class=task_class,
            available_models=available_models,
            user_preferences=user_preferences
        )

        if not ranking.recommended:
            # No valid recommendations after ranking
            return RoutingDecision(
                provider_id="",
                account_id="",
                backend_id="",
                model_id="",
                task_class=task_class,
                classification_confidence=confidence,
                policy_violations=[],
                allowed=False,
                reasoning=f"Task: {task_class.value}. {ranking.reasoning}"
            )

        recommended = ranking.recommended

        # Step 3: Validate against policy
        if not policy_rules:
            # No policy restrictions - allow recommendation
            return RoutingDecision(
                provider_id=recommended.provider_id,
                account_id=recommended.account_id,
                backend_id=recommended.backend_id,
                model_id=recommended.model_id,
                task_class=task_class,
                classification_confidence=confidence,
                policy_violations=[],
                allowed=True,
                reasoning=(
                    f"Task: {task_class.value} (confidence: {confidence:.2f}). "
                    f"{ranking.reasoning}. No policy restrictions."
                )
            )

        # Check if this is a backend switch
        is_backend_switch = (
            current_backend_id is not None and
            current_backend_id != recommended.backend_id
        )

        validator = PolicyValidator(policy_rules)
        violations = validator.validate_model_selection(
            provider_id=recommended.provider_id,
            account_id=recommended.account_id,
            backend_id=recommended.backend_id,
            model_id=recommended.model_id,
            estimated_cost=recommended.estimated_cost,
            is_backend_switch=is_backend_switch
        )

        # Check violations
        error_violations = [v for v in violations if v.severity == "error"]
        allowed = len(error_violations) == 0

        if not allowed:
            violation_summary = "; ".join(v.message for v in error_violations)
            reasoning = (
                f"Task: {task_class.value}. Recommended: {recommended.model_id}, "
                f"but DENIED by policy: {violation_summary}"
            )
        else:
            warnings = [v for v in violations if v.severity == "warning"]
            warning_summary = (
                f" Warnings: {'; '.join(v.message for v in warnings)}"
                if warnings else ""
            )
            reasoning = (
                f"Task: {task_class.value} (confidence: {confidence:.2f}). "
                f"{ranking.reasoning}. Policy: ALLOWED.{warning_summary}"
            )

        return RoutingDecision(
            provider_id=recommended.provider_id,
            account_id=recommended.account_id,
            backend_id=recommended.backend_id,
            model_id=recommended.model_id,
            task_class=task_class,
            classification_confidence=confidence,
            policy_violations=violations,
            allowed=allowed,
            reasoning=reasoning
        )
