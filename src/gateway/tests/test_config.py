"""Tests for Config Loading."""

import pytest
import tempfile
import os
from pathlib import Path

from gateway.config import load_config
from pydantic import ValidationError


@pytest.fixture
def temp_config_dir():
    """Create temporary config directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


def test_load_basic_config(temp_config_dir):
    """Test loading basic config."""
    config_file = temp_config_dir / "config.yaml"
    config_file.write_text(
        """
telegram:
  bot_token: "123456:ABC-DEF"
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"
  timeout: 30

event_polling:
  enabled: true
  interval_seconds: 10
  batch_size: 100

logging:
  level: "INFO"
  format: "json"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
    )

    config = load_config(str(config_file))

    assert config.telegram.bot_token == "123456:ABC-DEF"
    assert config.telegram.whitelist_user_ids == [12345]
    assert config.orchestrator.api_url == "http://localhost:8000"
    assert config.event_polling.enabled is True
    assert config.event_polling.interval_seconds == 10


def test_file_reference_resolution(temp_config_dir):
    """Test {file:...} reference resolution."""
    # Create secret file
    secret_file = temp_config_dir / "bot_token.txt"
    secret_file.write_text("987654:XYZ-SECRET")

    config_file = temp_config_dir / "config.yaml"
    config_file.write_text(
        f"""
telegram:
  bot_token: "{{file:{secret_file}}}"
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"

event_polling:
  enabled: true

logging:
  level: "INFO"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
    )

    config = load_config(str(config_file))

    # Token should be resolved from file
    assert config.telegram.bot_token == "987654:XYZ-SECRET"


def test_tilde_expansion(temp_config_dir):
    """Test tilde expansion in paths."""
    config_file = temp_config_dir / "config.yaml"
    config_file.write_text(
        """
telegram:
  bot_token: "test-token"
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"

event_polling:
  enabled: true

logging:
  level: "INFO"
  file: "~/.local/share/herdr-gateway/gateway.log"

state:
  storage: "sqlite"
  db_path: "~/.local/share/herdr-gateway/state.db"

ui:
  timezone: "UTC"
"""
    )

    config = load_config(str(config_file))

    # Paths should be expanded
    assert not config.logging.file.startswith("~")
    assert not config.state.db_path.startswith("~")
    assert config.logging.file.startswith(str(Path.home()))


def test_validation_error_missing_required():
    """Test validation error on missing required fields."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(
            """
telegram:
  # Missing bot_token
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"
"""
        )
        config_path = f.name

    try:
        with pytest.raises(ValidationError):
            load_config(config_path)
    finally:
        os.unlink(config_path)


def test_validation_error_invalid_type():
    """Test validation error on invalid type."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(
            """
telegram:
  bot_token: "test-token"
  whitelist_user_ids: "not-a-list"  # Should be list

orchestrator:
  api_url: "http://localhost:8000"

event_polling:
  enabled: true

logging:
  level: "INFO"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
        )
        config_path = f.name

    try:
        with pytest.raises(ValidationError):
            load_config(config_path)
    finally:
        os.unlink(config_path)


def test_missing_file_reference():
    """Test error when referenced file does not exist."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(
            """
telegram:
  bot_token: "{file:/nonexistent/file.txt}"
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"

event_polling:
  enabled: true

logging:
  level: "INFO"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
        )
        config_path = f.name

    try:
        with pytest.raises(FileNotFoundError):
            load_config(config_path)
    finally:
        os.unlink(config_path)


def test_default_values():
    """Test that default values are applied."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(
            """
telegram:
  bot_token: "test-token"
  whitelist_user_ids: [12345]

orchestrator:
  api_url: "http://localhost:8000"
  # timeout_seconds not specified - should use default

event_polling:
  enabled: true
  # interval_seconds not specified - should use default

logging:
  level: "INFO"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
        )
        config_path = f.name

    try:
        config = load_config(config_path)

        # Check defaults
        assert config.orchestrator.timeout == 30
        assert config.event_polling.interval_seconds == 2
        assert config.event_polling.batch_size == 100
    finally:
        os.unlink(config_path)


class TestSecretRedaction:
    def test_event_name_is_not_redacted(self):
        from gateway.logging_setup import redact_event_dict

        event = {"event": "default_subscriptions_initialized", "logger": "gateway.bot"}
        result = redact_event_dict(None, None, dict(event))
        assert result["event"] == "default_subscriptions_initialized"

    def test_bot_token_is_redacted(self):
        from gateway.logging_setup import redact_secrets

        value = "123456789:" + "A" * 35
        assert value not in redact_secrets(value)
        assert "[BOT_TOKEN]" in redact_secrets(value)

    def test_session_id_is_not_redacted(self):
        from gateway.logging_setup import redact_secrets

        value = "sess-remote-1792967732"
        assert redact_secrets(value) == value


def test_stt_backend_resolution():
    from gateway.config import SttConfig

    assert (
        SttConfig().resolved_service_url
        == "http://127.0.0.1:9005"
    )
    assert (
        SttConfig(backend="remote").resolved_service_url
        == "http://192.0.2.20:9000"
    )
    assert (
        SttConfig(
            backend="remote", service_url="http://override:9000"
        ).resolved_service_url
        == "http://override:9000"
    )


def test_webhook_secret_file_reference(temp_config_dir):
    secret_file = temp_config_dir / "webhook.secret"
    secret_file.write_text("super-secret-token\n")

    config_file = temp_config_dir / "config.yaml"
    config_file.write_text(
        f"""
telegram:
  bot_token: "123456:ABC-DEF"
  webhook:
    enabled: true
    url: "https://example.test/telegram-webhook"
    secret_token: "{{file:{secret_file}}}"

orchestrator:
  api_url: "http://localhost:8000"

event_polling:
  enabled: true

logging:
  level: "INFO"

state:
  storage: "sqlite"
  db_path: ":memory:"

ui:
  timezone: "UTC"
"""
    )

    config = load_config(str(config_file))
    assert config.telegram.webhook.secret_token == "super-secret-token"
    assert config.telegram.webhook.max_connections == 40
    assert "forum_topic_created" in config.telegram.webhook.allowed_updates
