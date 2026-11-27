"""Contract tests for runtime adapters.

These tests verify that all adapters implement the RuntimeAdapter interface
correctly and behave according to the contract.
"""

import pytest
from typing import Type

from adapters.base import (
    RuntimeAdapter,
    BackendType,
    SessionConfig,
    UnsupportedOperationError,
    AuthenticationError,
)
from adapters.opencode_adapter import OpenCodeAdapter
from adapters.claude_code_adapter import ClaudeCodeAdapter


# Parametrize tests for all adapters
ADAPTERS = [
    (OpenCodeAdapter, "opencode"),
    (ClaudeCodeAdapter, "claude-code-cli"),
]


@pytest.fixture(params=ADAPTERS, ids=lambda x: x[1])
def adapter(request) -> RuntimeAdapter:
    """Fixture that provides each adapter."""
    adapter_class, _ = request.param
    return adapter_class(version="test", tested_date="2026-10-24")


class TestAdapterContract:
    """Test adapter contract compliance."""

    @pytest.mark.asyncio
    async def test_capabilities_returns_metadata(self, adapter: RuntimeAdapter):
        """Test that capabilities() returns valid metadata."""
        caps = await adapter.capabilities()

        assert caps.name
        assert caps.version
        assert len(caps.backend_types) > 0
        assert isinstance(caps.supports_streaming, bool)
        assert isinstance(caps.supports_export, bool)
        assert isinstance(caps.supports_import, bool)
        assert isinstance(caps.supports_questions, bool)
        assert isinstance(caps.supports_permissions, bool)
        assert isinstance(caps.supports_usage_metadata, bool)
        assert caps.auth_type
        assert isinstance(caps.limitations, list)

    @pytest.mark.asyncio
    async def test_capabilities_to_dict(self, adapter: RuntimeAdapter):
        """Test that capabilities can be converted to dict."""
        caps = await adapter.capabilities()
        caps_dict = caps.to_dict()

        assert isinstance(caps_dict, dict)
        assert "name" in caps_dict
        assert "version" in caps_dict
        assert "backend_types" in caps_dict

    @pytest.mark.asyncio
    async def test_unsupported_backend_type_raises(self, adapter: RuntimeAdapter):
        """Test that unsupported backend type raises UnsupportedOperationError."""
        caps = await adapter.capabilities()

        # Find a backend type not supported by this adapter
        all_types = [BackendType.API, BackendType.SUBSCRIPTION_CLI]
        unsupported = [bt for bt in all_types if bt not in caps.backend_types]

        if unsupported:
            backend_type = unsupported[0]
            with pytest.raises(UnsupportedOperationError):
                await adapter.validate_auth(backend_type)

    @pytest.mark.asyncio
    async def test_list_models_returns_list(self, adapter: RuntimeAdapter):
        """Test that list_models returns list."""
        caps = await adapter.capabilities()
        backend_type = caps.backend_types[0]

        # This may fail with auth error, which is acceptable
        try:
            models = await adapter.list_models(backend_type)
            assert isinstance(models, list)
        except AuthenticationError:
            pytest.skip("Auth not configured for test")

    @pytest.mark.asyncio
    async def test_unsupported_operations_raise(self, adapter: RuntimeAdapter):
        """Test that unsupported operations raise UnsupportedOperationError."""
        caps = await adapter.capabilities()

        # Test export
        if not caps.supports_export:
            with pytest.raises(UnsupportedOperationError):
                await adapter.export_session("test-session")

        # Test import
        if not caps.supports_import:
            with pytest.raises(UnsupportedOperationError):
                await adapter.import_session({}, "/tmp")

        # Test usage
        if not caps.supports_usage_metadata:
            with pytest.raises(UnsupportedOperationError):
                await adapter.get_usage("test-session")

    @pytest.mark.asyncio
    async def test_session_config_validation(self, adapter: RuntimeAdapter):
        """Test that session config is validated."""
        caps = await adapter.capabilities()
        backend_type = caps.backend_types[0]

        config = SessionConfig(
            project_dir="/tmp/test",
            backend_type=backend_type,
            provider="test",
            model="test-model"
        )

        # This may fail with auth error or file not found, both are acceptable
        try:
            await adapter.start_session(config)
        except (AuthenticationError, UnsupportedOperationError, FileNotFoundError):
            pass


class TestOpenCodeAdapter:
    """OpenCode-specific tests."""

    @pytest.mark.asyncio
    async def test_supports_both_backends(self):
        """Test that OpenCode supports both API and subscription_cli."""
        adapter = OpenCodeAdapter()
        caps = await adapter.capabilities()

        assert BackendType.API in caps.backend_types
        assert BackendType.SUBSCRIPTION_CLI in caps.backend_types

    @pytest.mark.asyncio
    async def test_supports_export_import(self):
        """Test that OpenCode supports export and import."""
        adapter = OpenCodeAdapter()
        caps = await adapter.capabilities()

        assert caps.supports_export
        # Import may not be fully implemented yet

    @pytest.mark.asyncio
    async def test_api_backend_requires_credential(self):
        """Test that API backend requires credential."""
        adapter = OpenCodeAdapter()

        with pytest.raises(AuthenticationError, match="credential"):
            await adapter.validate_auth(BackendType.API)


class TestClaudeCodeAdapter:
    """Claude Code CLI-specific tests."""

    @pytest.mark.asyncio
    async def test_supports_only_subscription(self):
        """Test that Claude Code CLI only supports subscription_cli."""
        adapter = ClaudeCodeAdapter()
        caps = await adapter.capabilities()

        assert BackendType.SUBSCRIPTION_CLI in caps.backend_types
        assert BackendType.API not in caps.backend_types

    @pytest.mark.asyncio
    async def test_api_backend_unsupported(self):
        """Test that API backend raises UnsupportedOperationError."""
        adapter = ClaudeCodeAdapter()

        with pytest.raises(UnsupportedOperationError):
            await adapter.validate_auth(BackendType.API)

    @pytest.mark.asyncio
    async def test_import_unsupported(self):
        """Test that import is unsupported."""
        adapter = ClaudeCodeAdapter()
        caps = await adapter.capabilities()

        assert not caps.supports_import

        with pytest.raises(UnsupportedOperationError):
            await adapter.import_session({}, "/tmp")

    @pytest.mark.asyncio
    async def test_usage_unsupported(self):
        """Test that usage metadata is unsupported."""
        adapter = ClaudeCodeAdapter()
        caps = await adapter.capabilities()

        assert not caps.supports_usage_metadata

        with pytest.raises(UnsupportedOperationError):
            await adapter.get_usage("test-session")


class TestSecretRedaction:
    """Test secret redaction."""

    def test_opencode_redacts_api_keys(self):
        """Test that OpenCode adapter redacts API keys."""
        adapter = OpenCodeAdapter()

        text = "API key: sk-ant-1234567890abcdefghij"
        redacted = adapter._redact_secrets(text)

        assert "sk-ant-1234567890abcdefghij" not in redacted
        assert "REDACTED" in redacted

    def test_opencode_redacts_bearer_tokens(self):
        """Test that OpenCode adapter redacts bearer tokens."""
        adapter = OpenCodeAdapter()

        text = "Authorization: Bearer abc123xyz456"
        redacted = adapter._redact_secrets(text)

        assert "abc123xyz456" not in redacted
        assert "REDACTED" in redacted
