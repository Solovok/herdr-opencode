"""Runtime adapters package."""

from adapters.base import (
    RuntimeAdapter,
    AdapterCapabilities,
    BackendType,
    SessionConfig,
    SessionStatus,
    UsageInfo,
    AdapterError,
    AuthenticationError,
    QuotaExhaustedError,
    UnsupportedOperationError,
    ConnectionError,
    TimeoutError,
)
from adapters.opencode_adapter import OpenCodeAdapter
from adapters.claude_code_adapter import ClaudeCodeAdapter


__all__ = [
    # Base classes
    "RuntimeAdapter",
    "AdapterCapabilities",
    "BackendType",
    "SessionConfig",
    "SessionStatus",
    "UsageInfo",

    # Errors
    "AdapterError",
    "AuthenticationError",
    "QuotaExhaustedError",
    "UnsupportedOperationError",
    "ConnectionError",
    "TimeoutError",

    # Adapters
    "OpenCodeAdapter",
    "ClaudeCodeAdapter",
]
