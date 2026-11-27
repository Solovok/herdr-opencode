"""Claude Code CLI runtime adapter."""

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime

from .base import (
    RuntimeAdapter,
    AdapterCapabilities,
    BackendType,
    SessionConfig,
    SessionStatus,
    UsageInfo,
    AuthenticationError,
    QuotaExhaustedError,
    UnsupportedOperationError,
    ConnectionError,
)


class ClaudeCodeAdapter(RuntimeAdapter):
    """Adapter for Claude Code CLI runtime.

    Fallback implementation with some capability differences from OpenCode.
    """

    def __init__(
        self,
        version: str = "2.1.0",
        tested_date: Optional[str] = None,
        config_dir: Optional[Path] = None
    ):
        """Initialize adapter.

        Args:
            version: Claude Code CLI version
            tested_date: Date of last smoke test
            config_dir: Config directory (default: ~/.claude)
        """
        self.version = version
        self.tested_date = tested_date
        self.config_dir = config_dir or Path.home() / ".claude"

        # Active sessions
        self._sessions: Dict[str, subprocess.Popen] = {}

    async def capabilities(self) -> AdapterCapabilities:
        """Return Claude Code CLI capabilities."""
        return AdapterCapabilities(
            name="claude-code-cli",
            version=self.version,
            backend_types=[BackendType.SUBSCRIPTION_CLI],  # Only subscription
            supports_streaming=True,
            supports_export=True,  # via /export command
            supports_import=False,  # Not supported
            supports_questions=True,
            supports_permissions=True,
            supports_usage_metadata=False,  # No usage API
            auth_type="subscription",
            limitations=[
                "Subscription auth only (no API backend)",
                "No session import support",
                "No usage metadata API",
                "Export via /export command only",
                "PTY/shell/equipment state not transferred",
                "Requires claude CLI installed",
            ],
            tested_date=self.tested_date,
            smoke_test_passed=self.tested_date is not None,
        )

    async def validate_auth(
        self,
        backend_type: BackendType,
        credential_ref: Optional[str] = None
    ) -> bool:
        """Validate authentication.

        Only supports subscription CLI backend.
        """
        if backend_type != BackendType.SUBSCRIPTION_CLI:
            raise UnsupportedOperationError(
                f"Claude Code CLI only supports subscription_cli backend"
            )

        # Check auth status
        try:
            result = await self._run_command(
                ["claude", "auth", "status"],
                timeout=10
            )
            return result.returncode == 0
        except FileNotFoundError:
            raise AuthenticationError("claude CLI not found")
        except subprocess.CalledProcessError:
            raise AuthenticationError("Not authenticated")

    async def list_models(self, backend_type: BackendType) -> List[str]:
        """List available models.

        Claude Code CLI doesn't provide model list API.
        Return known models.
        """
        if backend_type != BackendType.SUBSCRIPTION_CLI:
            raise UnsupportedOperationError(
                "Claude Code CLI only supports subscription_cli backend"
            )

        # Known Claude models
        return [
            "claude-opus-4",
            "claude-sonnet-4",
            "claude-haiku-4",
        ]

    async def start_session(self, config: SessionConfig) -> str:
        """Start new Claude Code session."""
        if config.backend_type != BackendType.SUBSCRIPTION_CLI:
            raise UnsupportedOperationError(
                "Claude Code CLI only supports subscription_cli backend"
            )

        # Build command
        cmd = ["claude"]

        # Model selection
        if config.model:
            cmd.extend(["--model", config.model])

        # Working directory
        cmd.extend(["--cwd", config.project_dir])

        # Start process
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=config.project_dir
            )
        except FileNotFoundError:
            raise UnsupportedOperationError("claude CLI not found")

        session_id = f"claude-{process.pid}"
        self._sessions[session_id] = process

        return session_id

    async def send_message(
        self,
        session_id: str,
        message: str,
        timeout: Optional[int] = None
    ) -> None:
        """Send message to session."""
        process = self._sessions.get(session_id)
        if not process:
            raise ConnectionError(f"Session {session_id} not found")

        if process.returncode is not None:
            raise ConnectionError(f"Session {session_id} has terminated")

        try:
            process.stdin.write((message + "\n").encode())
            await process.stdin.drain()
        except BrokenPipeError:
            raise ConnectionError("Connection to runtime lost")

    async def get_status(self, session_id: str) -> SessionStatus:
        """Get session status."""
        process = self._sessions.get(session_id)

        if not process:
            return SessionStatus(
                session_id=session_id,
                state="stopped",
                error="Session not found"
            )

        if process.returncode is not None:
            return SessionStatus(
                session_id=session_id,
                state="failed" if process.returncode != 0 else "stopped",
                runtime_pid=process.pid,
                error=f"Exit code: {process.returncode}"
            )

        return SessionStatus(
            session_id=session_id,
            state="running",
            runtime_pid=process.pid,
            last_activity=datetime.now()
        )

    async def get_events(
        self,
        session_id: str,
        cursor: Optional[str] = None
    ) -> Dict[str, Any]:
        """Get session events."""
        raise UnsupportedOperationError(
            "Claude Code CLI does not provide event stream API"
        )

    async def request_permission_decision(
        self,
        session_id: str,
        permission_id: str,
        approved: bool
    ) -> None:
        """Send permission decision."""
        raise UnsupportedOperationError(
            "Claude Code CLI permission decisions are interactive only"
        )

    async def export_session(self, session_id: str) -> Dict[str, Any]:
        """Export session transcript.

        Uses /export command.
        """
        # Send /export command
        await self.send_message(session_id, "/export")

        # TODO: Parse export output
        raise UnsupportedOperationError(
            "Session export not yet fully implemented"
        )

    async def import_session(
        self,
        data: Dict[str, Any],
        project_dir: str
    ) -> str:
        """Import session transcript."""
        raise UnsupportedOperationError(
            "Claude Code CLI does not support session import"
        )

    async def get_usage(self, session_id: str) -> UsageInfo:
        """Get usage information."""
        raise UnsupportedOperationError(
            "Claude Code CLI does not provide usage metadata API"
        )

    async def stop_session(self, session_id: str) -> None:
        """Stop session."""
        process = self._sessions.get(session_id)
        if not process:
            return

        try:
            if process.returncode is None:
                process.stdin.write(b"/quit\n")
                await process.stdin.drain()

                # Wait for graceful shutdown
                try:
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
        except:
            if process.returncode is None:
                process.kill()
                await process.wait()
        finally:
            del self._sessions[session_id]

    async def _run_command(
        self,
        cmd: List[str],
        timeout: int = 30
    ) -> subprocess.CompletedProcess:
        """Run command and return result."""
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            raise

        return subprocess.CompletedProcess(
            args=cmd,
            returncode=process.returncode,
            stdout=stdout.decode(),
            stderr=stderr.decode()
        )
