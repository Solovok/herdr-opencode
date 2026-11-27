"""Tests for CredentialManager."""

import json
import pytest
from pathlib import Path
import tempfile
import shutil

from credentials.manager import CredentialManager, SecretMaskingError


@pytest.fixture
def temp_cred_dir():
    """Temporary directory for credential storage."""
    temp_dir = Path(tempfile.mkdtemp())
    yield temp_dir
    shutil.rmtree(temp_dir)


@pytest.fixture
def cred_manager(temp_cred_dir):
    """CredentialManager instance with temp directory."""
    return CredentialManager(fallback_dir=temp_cred_dir)


def test_store_and_get_credential(cred_manager):
    """Test storing and retrieving a credential."""
    key = "test_account_1"
    secret = "sk-test-secret-key-12345"

    # Store
    result = cred_manager.store(key, secret)

    assert result["storage_type"] in ["keyring", "encrypted_file"]
    assert result["storage_key"] == key or result["storage_key"].startswith("test_account")
    assert result["key_hint"] == "sk-...345"

    # Get
    retrieved = cred_manager.get(result["storage_type"], result["storage_key"])
    assert retrieved == secret


def test_store_empty_key_raises_error(cred_manager):
    """Test that empty key raises ValueError."""
    with pytest.raises(ValueError):
        cred_manager.store("", "secret")


def test_store_empty_secret_raises_error(cred_manager):
    """Test that empty secret raises ValueError."""
    with pytest.raises(ValueError):
        cred_manager.store("key", "")


def test_get_nonexistent_credential(cred_manager):
    """Test getting a nonexistent credential returns None."""
    result = cred_manager.get("encrypted_file", "nonexistent_key")
    assert result is None


def test_rotate_credential(cred_manager):
    """Test rotating a credential."""
    key = "test_account_rotate"
    old_secret = "sk-old-secret"
    new_secret = "sk-new-secret"

    # Store initial
    result = cred_manager.store(key, old_secret)
    storage_type = result["storage_type"]
    storage_key = result["storage_key"]

    # Rotate
    rotate_result = cred_manager.rotate(storage_type, storage_key, new_secret)

    # Verify new secret
    retrieved = cred_manager.get(storage_type, storage_key)
    assert retrieved == new_secret
    assert retrieved != old_secret


def test_delete_credential(cred_manager):
    """Test deleting a credential."""
    key = "test_account_delete"
    secret = "sk-delete-me"

    # Store
    result = cred_manager.store(key, secret)
    storage_type = result["storage_type"]
    storage_key = result["storage_key"]

    # Delete
    deleted = cred_manager.delete(storage_type, storage_key)
    assert deleted is True

    # Verify deleted
    retrieved = cred_manager.get(storage_type, storage_key)
    assert retrieved is None


def test_mask_value():
    """Test secret masking."""
    secret = "sk-ant-api03-1234567890abcdef"
    masked = CredentialManager._mask_value(secret)
    assert "sk-a" in masked
    assert "cdef" in masked
    assert "..." in masked
    assert "1234567890" not in masked


def test_make_hint():
    """Test hint creation."""
    secret = "sk-test-key"
    hint = CredentialManager._make_hint(secret)
    assert hint == "sk-...key"


def test_sanitize_error():
    """Test error sanitization."""
    secret = "sk-secret-key"
    error_msg = f"Authentication failed with key {secret}"

    sanitized = CredentialManager._sanitize_error(error_msg, secret)
    assert secret not in sanitized
    assert "***REDACTED***" in sanitized


def test_check_transcript_for_secrets():
    """Test transcript scanning for secrets."""
    manager = CredentialManager()

    # Clean transcript
    clean = "The API call succeeded with status 200"
    assert manager.check_transcript_for_secrets(clean, []) is True

    # Transcript with OpenAI key pattern
    dirty_openai = "Using key sk-proj-1234567890abcdefghijklmnopqrstuvwxyz"
    assert manager.check_transcript_for_secrets(dirty_openai, []) is False

    # Transcript with Anthropic key pattern
    dirty_anthropic = "Auth header: sk-ant-api03-1234567890abcdefghijklmnopqrstuv"
    assert manager.check_transcript_for_secrets(dirty_anthropic, []) is False


def test_redact_and_resolve_transcript(cred_manager):
    data = {
        "messages": [
            {
                "text": "key sk-" + "a" * 40 + " and Bearer " + "b" * 40
            }
        ]
    }

    redacted, ref = cred_manager.redact_transcript(data, "sess-1")

    assert ref["count"] == 2
    assert "sk-" not in json.dumps(redacted)
    assert cred_manager.check_transcript_for_secrets(
        json.dumps(redacted), []
    ) is True
    assert cred_manager.resolve_transcript(redacted, ref) == data


def test_redact_clean_transcript_returns_no_vault(cred_manager):
    data = {"messages": [{"text": "nothing secret here"}]}
    redacted, ref = cred_manager.redact_transcript(data, "sess-1")
    assert ref is None
    assert redacted == data


def test_store_with_metadata(cred_manager):
    """Test storing credential with metadata."""
    key = "test_with_meta"
    secret = "sk-secret"
    metadata = {
        "provider": "anthropic",
        "created_by": "test_user"
    }

    result = cred_manager.store(key, secret, metadata=metadata)

    # Should succeed
    assert result["storage_type"] in ["keyring", "encrypted_file"]

    # Should be able to retrieve
    retrieved = cred_manager.get(result["storage_type"], result["storage_key"])
    assert retrieved == secret


def test_sanitize_filename():
    """Test filename sanitization."""
    assert CredentialManager._sanitize_filename("test-key_123") == "test-key_123"
    assert CredentialManager._sanitize_filename("test@email.com") == "test_email_com"
    assert CredentialManager._sanitize_filename("key/with/slashes") == "key_with_slashes"
