"""Tests for OpenAI provider adapter."""

import pytest
from unittest.mock import Mock, patch
import httpx

from src.providers.openai.adapter import OpenAIAdapter


@pytest.fixture
def adapter():
    """Create OpenAI adapter instance."""
    return OpenAIAdapter()


def test_validate_credential_invalid_format(adapter):
    """Invalid key format should fail."""
    valid, error = adapter.validate_credential("invalid-key")
    assert not valid
    assert "format" in error.lower()


def test_validate_credential_success(adapter):
    """Valid key should pass."""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"data": [{"id": "gpt-4"}]}

    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.return_value = mock_response
        valid, error = adapter.validate_credential("sk-test-key-123")
        assert valid
        assert error is None


def test_validate_credential_unauthorized(adapter):
    """Unauthorized should fail with error message."""
    mock_response = Mock()
    mock_response.status_code = 401
    mock_response.json.return_value = {
        "error": {"message": "Incorrect API key provided"}
    }

    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.return_value = mock_response
        valid, error = adapter.validate_credential("sk-invalid-key")
        assert not valid
        assert "Incorrect API key" in error


def test_validate_credential_rate_limited(adapter):
    """Rate limit (429) should be treated as valid key."""
    mock_response = Mock()
    mock_response.status_code = 429

    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.return_value = mock_response
        valid, error = adapter.validate_credential("sk-valid-but-limited")
        assert valid
        assert error is None


def test_validate_credential_timeout(adapter):
    """Timeout should fail gracefully."""
    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = httpx.TimeoutException("Timeout")
        valid, error = adapter.validate_credential("sk-test-key")
        assert not valid
        assert "timeout" in error.lower()


def test_get_balance_returns_unknown(adapter):
    """OpenAI no longer provides balance API, should return unknown."""
    balance = adapter.get_balance("sk-test-key")
    assert balance is not None
    assert balance["balance"] == "unknown"
    assert balance["currency"] == "USD"
    assert "timestamp" in balance


def test_list_models_success(adapter):
    """Should list available models."""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "data": [
            {"id": "gpt-4"},
            {"id": "gpt-4-turbo"},
            {"id": "gpt-3.5-turbo"},
            {"id": "ft:gpt-3.5-turbo:org:custom"},  # Fine-tuned, should be filtered
            {"id": "davinci-002"}
        ]
    }

    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.return_value = mock_response
        models = adapter.list_models("sk-test-key")

        assert len(models) == 4
        assert "gpt-4" in models
        assert "gpt-4-turbo" in models
        assert "gpt-3.5-turbo" in models
        assert "davinci-002" in models
        # Fine-tuned model should be filtered out
        assert "ft:gpt-3.5-turbo:org:custom" not in models


def test_list_models_failure(adapter):
    """Failed request should return empty list."""
    mock_response = Mock()
    mock_response.status_code = 500

    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.return_value = mock_response
        models = adapter.list_models("sk-test-key")
        assert models == []


def test_list_models_exception(adapter):
    """Exception should return empty list."""
    with patch("httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.get.side_effect = Exception("Network error")
        models = adapter.list_models("sk-test-key")
        assert models == []
