"""Integration tests for Phase 6: Accounts and Providers full flow."""

import pytest
import os
from pathlib import Path

# Add src to path
import sys
src_path = Path(__file__).parent.parent.parent / "src"
sys.path.insert(0, str(src_path))

from credentials.manager import CredentialManager
from providers.anthropic import AnthropicAdapter
from providers.openai.adapter import OpenAIAdapter


@pytest.fixture
def credential_manager(tmp_path):
    """Create CredentialManager with temp storage."""
    return CredentialManager(fallback_dir=tmp_path)


def test_anthropic_adapter(credential_manager):
    """Test Anthropic adapter: validate auth, list models, check balance."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        pytest.skip("ANTHROPIC_API_KEY not set")

    # Store credential
    result = credential_manager.store("test:anthropic:main", api_key)
    storage_type = result["storage_type"]
    storage_key = result["storage_key"]

    # Retrieve and verify
    stored_key = credential_manager.get(storage_type, storage_key)
    assert stored_key == api_key

    # Validate auth via adapter
    adapter = AnthropicAdapter(api_key)
    assert adapter.validate_auth(), "Anthropic auth should be valid"

    # Get balance (always unknown for Anthropic)
    balance_info = adapter.get_balance()
    assert balance_info["status"] == "unknown"

    # List models
    models = adapter.list_models()
    assert len(models) > 0
    assert any("claude" in m.lower() for m in models)

    print(f"✅ Anthropic: {len(models)} models available")


def test_openai_adapter(credential_manager):
    """Test OpenAI adapter: validate auth, list models, check balance."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        pytest.skip("OPENAI_API_KEY not set")

    # Store credential
    result = credential_manager.store("test:openai:main", api_key)
    storage_type = result["storage_type"]
    storage_key = result["storage_key"]

    # Retrieve and verify
    stored_key = credential_manager.get(storage_type, storage_key)
    assert stored_key == api_key

    # Validate auth
    adapter = OpenAIAdapter(api_key)
    assert adapter.validate_auth(), "OpenAI auth should be valid"

    # Get balance
    balance_info = adapter.get_balance()
    assert "status" in balance_info

    # List models
    models = adapter.list_models()
    assert len(models) > 0
    assert any("gpt" in m.lower() for m in models)

    print(f"✅ OpenAI: {len(models)} models available")


def test_credential_storage(credential_manager):
    """Test credential store/get/delete cycle."""
    key = "test:provider:account"
    secret = "sk-test-secret-12345"

    # Store
    result = credential_manager.store(key, secret)
    storage_type = result["storage_type"]
    storage_key = result["storage_key"]

    # Retrieve
    assert credential_manager.get(storage_type, storage_key) == secret

    # Delete
    assert credential_manager.delete(storage_type, storage_key)
    assert credential_manager.get(storage_type, storage_key) is None

    print("✅ Credential storage cycle works")


def test_secret_masking(credential_manager):
    """Test that secrets are masked in error messages."""
    secret = "sk-ant-api03-secret-key-here"

    # The manager masks secrets in key_hint
    result = credential_manager.store("test:mask", secret)

    # key_hint should be masked
    assert secret not in result["key_hint"]
    assert "sk-" in result["key_hint"]
    assert "..." in result["key_hint"]

    print("✅ Secret masked successfully")


def test_no_auto_fallback():
    """
    Test that auth failure does NOT automatically switch provider/account.

    This is a design constraint - documented here as a test.
    """
    # Validate with invalid key should fail
    adapter = AnthropicAdapter()
    is_valid, error = adapter.validate_credential("invalid-key")

    # Should return False, not switch to another account
    assert not is_valid
    assert error is not None

    print("✅ No automatic fallback on auth failure")
