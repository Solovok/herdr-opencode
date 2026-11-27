"""Task classification using rule-based heuristics."""

import enum
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
import re


class TaskClass(str, enum.Enum):
    """Task classification types."""
    SMALL_CHANGE = "small_change"
    CODE_REVIEW = "code_review"
    DEBUGGING = "debugging"
    LARGE_IMPLEMENTATION = "large_implementation"
    ARCHITECTURE = "architecture"
    HARDWARE_IN_LOOP = "hardware_in_loop"
    DOCUMENTATION = "documentation"
    UNKNOWN = "unknown"


@dataclass
class ClassificationResult:
    """Result of task classification."""
    task_class: TaskClass
    confidence: float  # 0.0 to 1.0
    features: Dict[str, Any]  # Features used for classification
    reasoning: str  # Human-readable explanation


class TaskClassifier:
    """Rule-based task classifier.

    Analyzes metadata and context to classify task type without using LLM.
    Designed for explainability and reproducibility.
    """

    # Keywords for each task class
    KEYWORDS = {
        TaskClass.SMALL_CHANGE: [
            r'\bfix\s+typo\b', r'\brename\b', r'\bformat\b', r'\bstyle\b',
            r'\bupdate\s+comment\b', r'\badd\s+logging\b', r'\bsmall\s+fix\b'
        ],
        TaskClass.CODE_REVIEW: [
            r'\breview\b', r'\bcheck\s+code\b', r'\baudit\b', r'\binspect\b',
            r'\bfind\s+bugs\b', r'\bcode\s+quality\b'
        ],
        TaskClass.DEBUGGING: [
            r'\bdebug\b', r'\bfix\s+bug\b', r'\berror\b', r'\bcrash\b',
            r'\bfailing\s+test\b', r'\bwhy.*not\s+work\b', r'\bdiagnose\b'
        ],
        TaskClass.LARGE_IMPLEMENTATION: [
            r'\bimplement\b', r'\badd\s+feature\b', r'\bcreate\s+new\b',
            r'\bbuild\b', r'\bdevelop\b', r'\brefactor\b'
        ],
        TaskClass.ARCHITECTURE: [
            r'\barchitecture\b', r'\bdesign\b', r'\bplan\b', r'\bstructure\b',
            r'\bpattern\b', r'\bframework\b', r'\bscalability\b'
        ],
        TaskClass.HARDWARE_IN_LOOP: [
            r'\bflash\b', r'\bhardware\b', r'\bboard\b', r'\bmicrocontroller\b',
            r'\bSTM32\b', r'\bESP\b', r'\bserial\b', r'\btest\s+device\b'
        ],
        TaskClass.DOCUMENTATION: [
            r'\bdocument\b', r'\bwrite\s+docs\b', r'\bwrite.*documentation\b',
            r'\bREADME\b', r'\bcomment\b',
            r'\bexplain\b', r'\bguide\b', r'\btutorial\b', r'\bAPI\s+doc'
        ]
    }

    def classify(
        self,
        user_prompt: Optional[str] = None,
        diff_stats: Optional[Dict[str, int]] = None,
        required_tools: Optional[List[str]] = None,
        session_history: Optional[List[str]] = None,
        **kwargs
    ) -> ClassificationResult:
        """Classify task based on available context.

        Args:
            user_prompt: User's request text
            diff_stats: {"files_changed": N, "lines_added": N, "lines_deleted": N}
            required_tools: List of tool names required for task
            session_history: Recent commands/actions in session
            **kwargs: Additional context

        Returns:
            ClassificationResult with task class, confidence and reasoning
        """
        features = {}
        scores: Dict[TaskClass, float] = {tc: 0.0 for tc in TaskClass}

        # Analyze user prompt
        if user_prompt:
            features["prompt_length"] = len(user_prompt)
            features["prompt_keywords"] = []

            prompt_lower = user_prompt.lower()
            for task_class, patterns in self.KEYWORDS.items():
                for pattern in patterns:
                    if re.search(pattern, prompt_lower):
                        scores[task_class] += 1.0
                        features["prompt_keywords"].append((task_class.value, pattern))

        # Analyze diff stats
        if diff_stats:
            features["diff_stats"] = diff_stats
            files_changed = diff_stats.get("files_changed", 0)
            lines_changed = diff_stats.get("lines_added", 0) + diff_stats.get("lines_deleted", 0)

            if files_changed <= 2 and lines_changed <= 20:
                scores[TaskClass.SMALL_CHANGE] += 2.0
            elif files_changed > 10 or lines_changed > 500:
                scores[TaskClass.LARGE_IMPLEMENTATION] += 2.0

        # Analyze required tools
        if required_tools:
            features["required_tools"] = required_tools

            hardware_tools = {"serial", "flash", "device", "programmer"}
            if any(tool in required_tools for tool in hardware_tools):
                scores[TaskClass.HARDWARE_IN_LOOP] += 3.0

            if "read" in required_tools and len(required_tools) == 1:
                # Read-only → likely review or documentation
                scores[TaskClass.CODE_REVIEW] += 1.5
                scores[TaskClass.DOCUMENTATION] += 1.0

        # Analyze session history
        if session_history:
            features["recent_commands"] = len(session_history)

            # Multiple failed attempts → debugging
            if len(session_history) > 5:
                fail_patterns = [r'error', r'failed', r'exception']
                fails = sum(
                    1 for cmd in session_history
                    for pattern in fail_patterns
                    if re.search(pattern, cmd.lower())
                )
                if fails > 2:
                    scores[TaskClass.DEBUGGING] += 2.0

        # Select best match
        if max(scores.values()) > 0:
            best_class = max(scores.items(), key=lambda x: x[1])[0]
            max_score = scores[best_class]
            confidence = min(max_score / 5.0, 1.0)  # Normalize to 0-1
        else:
            best_class = TaskClass.UNKNOWN
            confidence = 0.0
            max_score = 0.0

        # Build reasoning
        reasoning_parts = []
        if features.get("prompt_keywords"):
            reasoning_parts.append(
                f"Keywords matched: {len(features['prompt_keywords'])} patterns"
            )
        if diff_stats:
            reasoning_parts.append(
                f"Diff: {diff_stats.get('files_changed', 0)} files, "
                f"{diff_stats.get('lines_added', 0) + diff_stats.get('lines_deleted', 0)} lines"
            )
        if required_tools:
            reasoning_parts.append(f"Tools: {', '.join(required_tools[:3])}")

        reasoning = (
            f"Classified as {best_class.value} (score: {max_score:.1f}). "
            + " | ".join(reasoning_parts) if reasoning_parts else "No strong signals"
        )

        return ClassificationResult(
            task_class=best_class,
            confidence=confidence,
            features=features,
            reasoning=reasoning
        )
