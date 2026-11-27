# Runtime Adapters

Abstraction layer over OpenCode, Claude Code CLI, and future runtimes.

## Purpose

Provide uniform interface to different AI coding agent runtimes while respecting their capabilities and limitations.

## Adapter Contract

All adapters must implement `RuntimeAdapter` interface:

```python
from abc import ABC, abstractmethod
from typing import Dict, List, Optional

class RuntimeAdapter(ABC):
    """Base interface for runtime adapters."""
    
    @abstractmethod
    async def capabilities(self) -> Dict:
        """Return runtime capabilities."""
        pass
    
    @abstractmethod
    async def validate_auth(self, credential_ref: str) -> bool:
        """Validate authentication."""
        pass
    
    @abstractmethod
    async def list_models(self) -> List[str]:
        """List available models."""
        pass
    
    @abstractmethod
    async def start_session(self, config: Dict) -> str:
        """Start new session, return runtime_session_id."""
        pass
    
    @abstractmethod
    async def send_message(self, session_id: str, message: str):
        """Send message to session."""
        pass
    
    @abstractmethod
    async def get_status(self, session_id: str) -> Dict:
        """Get session status."""
        pass
    
    @abstractmethod
    async def export_session(self, session_id: str) -> Dict:
        """Export session transcript."""
        pass
    
    @abstractmethod
    async def import_session(self, data: Dict, project_dir: str) -> str:
        """Import session transcript."""
        pass
    
    @abstractmethod
    async def stop_session(self, session_id: str):
        """Stop session."""
        pass
```

## Capabilities

Adapters declare their capabilities:

```python
{
    "name": "opencode",
    "version": "1.2.3",
    "supports_streaming": True,
    "supports_export": True,
    "supports_import": True,
    "supports_questions": True,
    "supports_permissions": True,
    "supports_usage_metadata": True,
    "auth_type": "api_key",
    "backend_types": ["api", "subscription_cli"],
    "limitations": [
        "Export does not include PTY state",
        "Import creates new runtime session"
    ]
}
```

## OpenCode Adapter

Implementation for OpenCode runtime.

```python
from adapters.opencode_adapter import OpenCodeAdapter

adapter = OpenCodeAdapter(version="1.2.3")

# Check capabilities
caps = await adapter.capabilities()

# Start session
session_id = await adapter.start_session({
    "project_dir": "/path/to/project",
    "backend": "api",
    "provider": "anthropic",
    "model": "claude-opus-4",
    "credential_ref": "cred_ref_123"
})
```

## Claude Code CLI Adapter

Fallback implementation for Claude Code CLI.

Differences from OpenCode adapter noted in capabilities.

## Process Management

Adapters manage runtime processes:

- Controlled environment (no leaked credentials in args)
- Stdout/stderr capture with size limits
- Secret redaction in output
- Exit code and termination reason tracking
- Distinction between runtime exit, timeout, and UI loss

## Error Handling

```python
class AdapterError(Exception):
    """Base adapter error."""

class AuthenticationError(AdapterError):
    """Authentication failed."""

class QuotaExhaustedError(AdapterError):
    """Provider quota exhausted."""

class UnsupportedOperationError(AdapterError):
    """Operation not supported by this adapter."""
```

## Contract Tests

Each adapter must pass contract tests:

```bash
pytest tests/contract/test_runtime_adapter.py --adapter=opencode
pytest tests/contract/test_runtime_adapter.py --adapter=claude-code-cli
```

Tests verify:
- All interface methods implemented
- Capabilities accurately reported
- Unsupported operations return proper error
- Secrets redacted in logs and errors
- Export/import format stability

## Versioning

Adapters are versioned alongside runtime:

```python
adapter = OpenCodeAdapter(
    version="1.2.3",
    tested_date="2026-10-18",
    smoke_test_passed=True
)
```

Don't auto-update runtime without validation.

## See Also

- `docs/src/09_API_и_подписочные_backends.md` - Backend specification
- `docs/src/03_OpenCode_вместо_Claude_Code_CLI.md` - OpenCode pilot plan
