"""Tests for task classifier."""

import pytest
from src.router.task_classifier import TaskClassifier, TaskClass


class TestTaskClassifier:
    """Test rule-based task classification."""

    def setup_method(self):
        """Setup for each test."""
        self.classifier = TaskClassifier()

    def test_small_change_detection(self):
        """Test detection of small changes."""
        result = self.classifier.classify(
            user_prompt="Fix typo in README",
            diff_stats={"files_changed": 1, "lines_added": 1, "lines_deleted": 1}
        )

        assert result.task_class == TaskClass.SMALL_CHANGE
        assert result.confidence > 0.5
        assert "typo" in result.reasoning.lower() or "1 files" in result.reasoning

    def test_code_review_detection(self):
        """Test detection of code review tasks."""
        result = self.classifier.classify(
            user_prompt="Review the authentication module for security issues",
            required_tools=["read"]
        )

        assert result.task_class == TaskClass.CODE_REVIEW
        assert result.confidence > 0.3

    def test_debugging_detection(self):
        """Test detection of debugging tasks."""
        result = self.classifier.classify(
            user_prompt="Debug why the server crashes on startup",
            session_history=[
                "error: connection refused",
                "failed to start",
                "exception in handler"
            ]
        )

        assert result.task_class == TaskClass.DEBUGGING
        assert result.confidence > 0.1  # Lower threshold - prompt has 1 match

    def test_large_implementation_detection(self):
        """Test detection of large implementation."""
        result = self.classifier.classify(
            user_prompt="Implement OAuth2 authentication flow",
            diff_stats={"files_changed": 15, "lines_added": 800, "lines_deleted": 50}
        )

        assert result.task_class == TaskClass.LARGE_IMPLEMENTATION
        assert result.confidence > 0.5

    def test_architecture_detection(self):
        """Test detection of architecture tasks."""
        result = self.classifier.classify(
            user_prompt="Design the microservices architecture for the payment system"
        )

        assert result.task_class == TaskClass.ARCHITECTURE
        assert result.confidence > 0.2

    def test_hardware_in_loop_detection(self):
        """Test detection of hardware tasks."""
        result = self.classifier.classify(
            user_prompt="Flash firmware to STM32 board and test",
            required_tools=["flash", "serial"]
        )

        assert result.task_class == TaskClass.HARDWARE_IN_LOOP
        assert result.confidence > 0.5

    def test_documentation_detection(self):
        """Test detection of documentation tasks."""
        result = self.classifier.classify(
            user_prompt="Write API documentation for the REST endpoints"
        )

        assert result.task_class == TaskClass.DOCUMENTATION
        assert result.confidence >= 0.2

    def test_unknown_classification(self):
        """Test fallback to unknown."""
        result = self.classifier.classify(
            user_prompt="Something unclear"
        )

        assert result.task_class == TaskClass.UNKNOWN
        assert result.confidence == 0.0

    def test_reproducibility(self):
        """Test that same inputs produce same results."""
        prompt = "Fix bug in authentication"

        result1 = self.classifier.classify(user_prompt=prompt)
        result2 = self.classifier.classify(user_prompt=prompt)

        assert result1.task_class == result2.task_class
        assert result1.confidence == result2.confidence

    def test_features_logged(self):
        """Test that features are captured for explainability."""
        result = self.classifier.classify(
            user_prompt="Refactor database layer",
            diff_stats={"files_changed": 5, "lines_added": 200, "lines_deleted": 150},
            required_tools=["read", "write"]
        )

        assert "diff_stats" in result.features
        assert "required_tools" in result.features
        assert "prompt_length" in result.features
