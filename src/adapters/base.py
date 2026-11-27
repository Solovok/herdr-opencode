"""Base interface for runtime adapters."""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class BackendType(str, Enum):
    """Backend access type."""
    API = "api"
    SUBSCRIPTION_CLI = "subscription_cli"


class AdapterError(Exception):
    """Base adapter error."""
    pass


class AuthenticationError(AdapterError):
    """Authentication failed."""
    pass


class QuotaExhaustedError(AdapterError):
    """Provider quota exhausted."""
    pass


class UnsupportedOperationError(AdapterError):
    """Operation not supported by this adapter."""
    pass


class SessionNotFoundError(AdapterError):
    """Runtime session does not exist."""
    pass


class ConnectionError(AdapterError):
    """Connection lost to runtime."""
    pass


class TimeoutError(AdapterError):
    """Operation timed out."""
    pass


@dataclass
class AdapterCapabilities:
    """Adapter capabilities metadata."""
    name: str
    version: str
    backend_types: List[BackendType]

    # Feature support
    supports_streaming: bool
    supports_export: bool
    supports_import: bool
    supports_questions: bool
    supports_permissions: bool
    supports_usage_metadata: bool

    # Auth
    auth_type: str  # "api_key", "oauth", "subscription"

    # Limitations
    limitations: List[str]

    # Version info
    tested_date: Optional[str] = None
    smoke_test_passed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "version": self.version,
            "backend_types": [bt.value for bt in self.backend_types],
            "supports_streaming": self.supports_streaming,
            "supports_export": self.supports_export,
            "supports_import": self.supports_import,
            "supports_questions": self.supports_questions,
            "supports_permissions": self.supports_permissions,
            "supports_usage_metadata": self.supports_usage_metadata,
            "auth_type": self.auth_type,
            "limitations": self.limitations,
            "tested_date": self.tested_date,
            "smoke_test_passed": self.smoke_test_passed,
        }


@dataclass
class SessionConfig:
    """Configuration for starting a session."""
    project_dir: str
    backend_type: BackendType
    provider: str
    model: str
    credential_ref: Optional[str] = None

    # Optional settings
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    tools: Optional[List[str]] = None
    env_vars: Optional[Dict[str, str]] = None


@dataclass
class SessionStatus:
    """Session runtime status."""
    session_id: str
    state: str  # "starting", "running", "waiting_user", "stopped", "failed"
    runtime_pid: Optional[int] = None
    last_activity: Optional[datetime] = None
    error: Optional[str] = None


@dataclass
class UsageInfo:
    """Usage information from runtime."""
    tokens_input: Optional[int] = None
    tokens_output: Optional[int] = None
    tokens_cached: Optional[int] = None
    tokens_reasoning: Optional[int] = None
    requests_count: Optional[int] = None
    cost: Optional[float] = None
    currency: Optional[str] = None
    source: str = "runtime_metadata"  # "official_api", "runtime_metadata", "estimate"


class RuntimeAdapter(ABC):
    """Base interface for runtime adapters.

    Each adapter wraps a specific runtime (OpenCode, Claude Code CLI, etc)
    and provides uniform interface while respecting runtime limitations.
    """

    @abstractmethod
    async def capabilities(self) -> AdapterCapabilities:
        """Return runtime capabilities.

        Should be cached with version and check timestamp.
        """
        pass

    @abstractmethod
    async def validate_auth(
        self,
        backend_type: BackendType,
        credential_ref: Optional[str] = None
    ) -> bool:
        """Validate authentication for given backend.

        Args:
            backend_type: API or subscription_cli
            credential_ref: Reference to stored credential (for API backend)

        Returns:
            True if auth is valid

        Raises:
            AuthenticationError: If auth fails
            UnsupportedOperationError: If backend type not supported
        """
        pass

    @abstractmethod
    async def list_models(self, backend_type: BackendType) -> List[str]:
        """List available models for backend.

        Args:
            backend_type: API or subscription_cli

        Returns:
            List of model IDs

        Raises:
            AuthenticationError: If auth needed
            UnsupportedOperationError: If backend type not supported
        """
        pass

    @abstractmethod
    async def start_session(self, config: SessionConfig) -> str:
        """Start new session.

        Args:
            config: Session configuration

        Returns:
            Runtime session ID

        Raises:
            AuthenticationError: If auth fails
            QuotaExhaustedError: If quota exhausted
            UnsupportedOperationError: If operation not supported
        """
        pass

    @abstractmethod
    async def send_message(
        self,
        session_id: str,
        message: str,
        timeout: Optional[int] = None
    ) -> None:
        """Send message to session.

        Args:
            session_id: Runtime session ID
            message: Message to send
            timeout: Optional timeout in seconds

        Raises:
            ConnectionError: If connection lost
            TimeoutError: If operation times out
        """
        pass

    @abstractmethod
    async def get_status(self, session_id: str) -> SessionStatus:
        """Get session status.

        Args:
            session_id: Runtime session ID

        Returns:
            Session status
        """
        pass

    @abstractmethod
    async def get_events(
        self,
        session_id: str,
        cursor: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get session events.

        Args:
            session_id: Runtime session ID
            cursor: Optional cursor for pagination

        Returns:
            Dictionary with 'events' and optional 'next_cursor'

        Raises:
            UnsupportedOperationError: If events not supported
        """
        pass

    @abstractmethod
    async def request_permission_decision(
        self,
        session_id: str,
        permission_id: str,
        approved: bool
    ) -> None:
        """Send permission decision to runtime.

        Args:
            session_id: Runtime session ID
            permission_id: Permission request ID
            approved: Whether permission is granted

        Raises:
            UnsupportedOperationError: If permissions not supported
        """
        pass

    @abstractmethod
    async def export_session(self, session_id: str) -> Dict[str, Any]:
        """Export session transcript.

        Args:
            session_id: Runtime session ID

        Returns:
            Transcript data (must not contain secrets)

        Raises:
            UnsupportedOperationError: If export not supported
        """
        pass

    @abstractmethod
    async def import_session(
        self,
        data: Dict[str, Any],
        project_dir: str
    ) -> str:
        """Import session transcript.

        Args:
            data: Transcript data
            project_dir: Project directory path

        Returns:
            New runtime session ID

        Raises:
            UnsupportedOperationError: If import not supported
        """
        pass

    @abstractmethod
    async def get_usage(self, session_id: str) -> UsageInfo:
        """Get usage information for session.

        Args:
            session_id: Runtime session ID

        Returns:
            Usage information (unknown values as None, not 0)

        Raises:
            UnsupportedOperationError: If usage metadata not available
        """
        pass

    @abstractmethod
    async def stop_session(self, session_id: str) -> None:
        """Stop session.

        Args:
            session_id: Runtime session ID
        """
        pass
