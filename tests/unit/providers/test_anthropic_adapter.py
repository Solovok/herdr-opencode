"""Tests for AnthropicAdapter."""

import pytest
from unittest.mock import Mock, patch
import httpx

from src.providers.anthropic import AnthropicAdapter


@pytest.fixture
def adapter():
    """AnthropicAdapter instance."""
    return AnthropicAdapter()


def test_known_models(adapter):
    """Known models list is defined."""
    assert len(adapter.KNOWN_MODELS) > 0
    assert "claude-opus-5-5" in adapter.KNOWN_MODELS
    assert "claude-sonnet-5-5" in adapter.KNOWN_MODELS


def test_validate_credential_invalid_format(adapter):
    """Invalid credential format rejected."""
    is_valid, error = adapter.validate_credential("invalid-key")
    assert not is_valid
    assert "format" in error.lower()


def test_validate_credential_success(adapter):
    """Valid credential accepted."""
    with patch("httpx.Client.post") as mock_post:
        mock_response = Mock()
        mock_response.status_code = 400  # Auth passed, request invalid (OK)
        mock_post.return_value = mock_response

        is_valid, error = adapter.validate_credential("sk-ant-test123")
        assert is_valid
        assert error is None


def test_validate_credential_unauthorized(adapter):
    """Unauthorized credential rejected."""
    with patch("httpx.Client.post") as mock_post:
        mock_response = Mock()
        mock_response.status_code = 401
        mock_post.return_value = mock_response

        is_valid, error = adapter.validate_credential("sk-ant-invalid")
        assert not is_valid
        assert "unauthorized" in error.lower() or "invalid" in error.lower()


def test_validate_credential_rate_limited(adapter):
    """Rate limiting handled."""
    with patch("httpx.Client.post") as mock_post:
        mock_response = Mock()
        mock_response.status_code = 429
        mock_post.return_value = mock_response

        is_valid, error = adapter.validate_credential("sk-ant-test")
        assert not is_valid
        assert "rate" in error.lower()


def test_validate_credential_timeout(adapter):
    """Timeout handled."""
    with patch("httpx.Client.post") as mock_post:
        mock_post.side_effect = httpx.TimeoutException("timeout")

        is_valid, error = adapter.validate_credential("sk-ant-test")
        assert not is_valid
        assert "timeout" in error.lower()


def test_get_balance_returns_unavailable(adapter):
    """Balance returns unavailable (no public API)."""
    balance = adapter.get_balance("sk-ant-test")

    assert balance is not None
    assert balance["amount"] == "unknown"
    assert balance["currency"] == "USD"
    assert balance["source"] == "unavailable"
    assert "note" in balance


def test_list_models_returns_known(adapter):
    """List models returns known models."""
    models = adapter.list_models("sk-ant-test")

    assert len(models) > 0
    assert "claude-opus-5-5" in models
    assert "claude-sonnet-5-5" in models
    assert "claude-haiku-5-5" in models
