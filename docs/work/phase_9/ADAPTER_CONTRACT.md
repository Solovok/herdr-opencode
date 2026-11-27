# Backend Adapter Contract Specification

## Overview

This document defines the contract that all runtime adapters MUST implement. An adapter is responsible for:

1. Managing runtime process lifecycle
2. Translating orchestrator operations to runtime commands
3. Parsing runtime output into structured events
4. Declaring capabilities explicitly
5. Redacting secrets from all output

## Core Interface

```python
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

class BackendAdapter(ABC):
    """Base class for all runtime adapters."""
    
    @abstractmethod
    def capabilities(self) -> AdapterCapabilities:
        """Return adapter capabilities metadata."""
        pass
    
    @abstractmethod
    def validate_auth(
        self,
        backend_type: str,
        credential: Optional[str] = None
    ) -> AuthValidation:
        """Validate authentication for backend type."""
        pass
    
    @abstractmethod
    def list_models(self, backend_type: str) -> List[str]:
        """List available models for backend type."""
        pass
    
    @abstractmethod
    def start_session(self, config: SessionConfig) -> str:
        """Start new session, return session_id."""
        pass
    
    @abstractmethod
    def send_message(
        self,
        session_id: str,
        message: str
    ) -> None:
        """Send message to session."""
        pass
    
    @abstractmethod
    def get_status(self, session_id: str) -> SessionStatus:
        """Get current session status."""
        pass
    
    @abstractmethod
    def get_events(
        self,
        session_id: str,
        since: Optional[int] = None
    ) -> List[SessionEvent]:
        """Get session events since sequence number."""
        pass
    
    @abstractmethod
    def request_permission_decision(
        self,
        session_id: str,
        request_id: str,
        approved: bool
    ) -> None:
        """Send permission decision to session."""
        pass
    
    @abstractmethod
    def export_session(self, session_id: str) -> str:
        """Export session transcript, return file path."""
        pass
    
    @abstractmethod
    def import_session(
        self,
        transcript_path: str,
        config: SessionConfig
    ) -> str:
        """Import session from transcript, return session_id."""
        pass
    
    @abstractmethod
    def get_usage(self, session_id: str) -> Optional[UsageMetadata]:
        """Get usage metadata if available."""
        pass
    
    @abstractmethod
    def stop_session(self, session_id: str) -> None:
        """Stop session gracefully."""
        pass
```

## Data Structures

### AdapterCapabilities

```python
@dataclass
class AdapterCapabilities:
    """Adapter capabilities metadata."""
    adapter_name: str
    version: str
    supported_backends: List[str]  # ["api", "subscription_cli"]
    supported_models: List[str]
    features: Dict[str, bool]  # Feature flags
    limitations: Dict[str, Any]  # Known constraints
    tested_cli_version: Optional[str] = None
    smoke_test_date: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response."""
        return {
            "adapter_name": self.adapter_name,
            "version": self.version,
            "supported_backends": self.supported_backends,
            "supported_models": self.supported_models,
            "features": self.features,
            "limitations": self.limitations,
            "tested_cli_version": self.tested_cli_version,
            "smoke_test_date": self.smoke_test_date,
        }
```

**Required Features:**
- `streaming` - Supports streaming output
- `tools` - Supports tool calling
- `export_session` - Can export transcripts
- `import_session` - Can import transcripts
- `usage_metadata` - Provides usage stats

### SessionConfig

```python
@dataclass
class SessionConfig:
    """Session configuration."""
    backend_type: str  # "api" or "subscription_cli"
    model_id: str
    project_path: str
    credential: Optional[str] = None  # Required for api backend
    working_dir: Optional[str] = None
    environment: Optional[Dict[str, str]] = None
```

### SessionStatus

```python
@dataclass
class SessionStatus:
    """Session status."""
    session_id: str
    state: str  # "running", "waiting_user", "waiting_permission", etc.
    runtime_session_id: str
    created_at: str
    last_activity: str
```

### SessionEvent

```python
@dataclass
class SessionEvent:
    """Session event."""
    sequence: int
    event_type: str  # "message", "tool_call", "permission_request", etc.
    timestamp: str
    payload: Dict[str, Any]
```

### AuthValidation

```python
@dataclass
class AuthValidation:
    """Auth validation result."""
    is_valid: bool
    message: str
    details: Optional[Dict[str, Any]] = None
```

### UsageMetadata

```python
@dataclass
class UsageMetadata:
    """Usage metadata."""
    input_tokens: int
    output_tokens: int
    cached_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    requests_count: int = 1
    source: str = "runtime_metadata"  # Source of data
```

## Exceptions

### UnsupportedOperationError

```python
class UnsupportedOperationError(Exception):
    """Raised when operation not supported by adapter."""
    
    def __init__(
        self,
        adapter: str,
        operation: str,
        reason: str
    ):
        self.adapter = adapter
        self.operation = operation
        self.reason = reason
        super().__init__(
            f"{adapter} does not support {operation}: {reason}"
        )
```

**Usage:**
```python
if not self.capabilities().features.get("import_session"):
    raise UnsupportedOperationError(
        adapter=self.adapter_name,
        operation="import_session",
        reason="Session import not implemented"
    )
```

## Contract Requirements

### 1. Capabilities Declaration

**MUST:**
- Return complete capabilities metadata
- List all supported backends
- Declare all supported features
- Document known limitations

**MUST NOT:**
- Omit capabilities that exist
- Declare capabilities not implemented
- Return empty/null capabilities

**Example:**
```python
def capabilities(self) -> AdapterCapabilities:
    return AdapterCapabilities(
        adapter_name="opencode",
        version="2.0.0",
        supported_backends=["api", "subscription_cli"],
        supported_models=[
            "claude-opus-5",
            "claude-sonnet-5",
            "claude-haiku-5"
        ],
        features={
            "streaming": True,
            "tools": True,
            "export_session": True,
            "import_session": True,
            "usage_metadata": True,
        },
        limitations={
            "max_tokens": 200000,
            "requires_daemon": True,
        },
        tested_cli_version="2.0.0",
        smoke_test_date="2025-01-15"
    )
```

### 2. Backend Type Handling

**MUST:**
- Check backend type in validate_auth()
- Raise UnsupportedOperationError for unsupported types
- Never silently fallback to different backend

**MUST NOT:**
- Accept any backend type without validation
- Switch backend types automatically
- Return success for unsupported backend

**Example:**
```python
def validate_auth(
    self,
    backend_type: str,
    credential: Optional[str] = None
) -> AuthValidation:
    if backend_type not in self.capabilities().supported_backends:
        raise UnsupportedOperationError(
            adapter=self.adapter_name,
            operation=f"{backend_type}_backend",
            reason=f"Only supports: {self.capabilities().supported_backends}"
        )
    
    if backend_type == "api" and not credential:
        return AuthValidation(
            is_valid=False,
            message="API backend requires credential"
        )
    
    # Actual validation...
```

### 3. Secret Redaction

**MUST:**
- Redact all credentials in logs
- Redact subprocess output
- Redact error messages
- Use consistent redaction patterns

**MUST NOT:**
- Log raw credentials
- Return credentials in responses
- Pass credentials in URLs
- Store credentials in process args

**Example:**
```python
SECRET_PATTERNS = [
    (re.compile(r'sk-[a-zA-Z0-9\-]{20,}', re.IGNORECASE), 
     '***REDACTED***'),
    (re.compile(r'(bearer\s+)([a-zA-Z0-9\-._~+/]+=*)', re.IGNORECASE), 
     r'\1***REDACTED***'),
]

def _redact_secrets(self, text: str) -> str:
    for pattern, replacement in self.SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
```

### 4. Process Management

**MUST:**
- Track process state
- Handle process crashes
- Clean up on stop
- Capture stdout/stderr

**MUST NOT:**
- Leave zombie processes
- Block indefinitely
- Leak file descriptors
- Ignore SIGTERM

**Example:**
```python
def start_session(self, config: SessionConfig) -> str:
    cmd = self._build_command(config)
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self._build_env(config)
        )
        
        session_id = self._generate_session_id()
        self._processes[session_id] = process
        
        return session_id
        
    except Exception as e:
        logger.error(
            "Failed to start session",
            error=self._redact_secrets(str(e))
        )
        raise
```

### 5. Unsupported Operations

**MUST:**
- Raise UnsupportedOperationError explicitly
- Include clear reason
- Reference capabilities

**MUST NOT:**
- Return None silently
- Return empty/default values
- Attempt partial implementation

**Example:**
```python
def import_session(
    self,
    transcript_path: str,
    config: SessionConfig
) -> str:
    if not self.capabilities().features.get("import_session"):
        raise UnsupportedOperationError(
            adapter=self.adapter_name,
            operation="import_session",
            reason="This adapter requires manual session recreation"
        )
    
    # Actual implementation...
```

### 6. Session State Tracking

**MUST:**
- Track all active sessions
- Update state on events
- Handle concurrent sessions
- Provide accurate status

**MUST NOT:**
- Mix session state
- Return stale status
- Lose session references

**Example:**
```python
def get_status(self, session_id: str) -> SessionStatus:
    if session_id not in self._sessions:
        raise ValueError(f"Session {session_id} not found")
    
    session = self._sessions[session_id]
    process = self._processes.get(session_id)
    
    if process and process.poll() is not None:
        state = "completed" if process.returncode == 0 else "failed"
    else:
        state = self._parse_state(session)
    
    return SessionStatus(
        session_id=session_id,
        state=state,
        runtime_session_id=session.runtime_id,
        created_at=session.created_at,
        last_activity=session.last_activity
    )
```

### 7. Event Streaming

**MUST:**
- Maintain event sequence
- Parse runtime output
- Return events since cursor
- Include all event types

**MUST NOT:**
- Skip events
- Reorder events
- Duplicate events
- Lose event data

**Example:**
```python
def get_events(
    self,
    session_id: str,
    since: Optional[int] = None
) -> List[SessionEvent]:
    if session_id not in self._sessions:
        raise ValueError(f"Session {session_id} not found")
    
    session = self._sessions[session_id]
    events = session.events
    
    if since is not None:
        events = [e for e in events if e.sequence > since]
    
    return events
```

## Testing Contract Compliance

### Contract Test Structure

```python
import pytest
from adapters.base_adapter import BackendAdapter
from adapters.opencode_adapter import OpenCodeAdapter
from adapters.claude_code_adapter import ClaudeCodeAdapter

@pytest.fixture(params=["opencode", "claude-code-cli"])
def adapter(request) -> BackendAdapter:
    """Test all adapters."""
    if request.param == "opencode":
        return OpenCodeAdapter()
    elif request.param == "claude-code-cli":
        return ClaudeCodeAdapter()
```

### Required Tests

**1. Capabilities:**
```python
def test_capabilities_returns_metadata(adapter):
    caps = adapter.capabilities()
    assert caps.adapter_name
    assert caps.version
    assert len(caps.supported_backends) > 0
    assert len(caps.supported_models) > 0
    assert isinstance(caps.features, dict)
```

**2. Unsupported Backend:**
```python
def test_unsupported_backend_type_raises(adapter):
    with pytest.raises(UnsupportedOperationError):
        adapter.validate_auth(backend_type="fake_backend")
```

**3. Secret Redaction:**
```python
def test_redacts_api_keys(adapter):
    text = "API key: sk-ant-1234567890abcdefghij"
    redacted = adapter._redact_secrets(text)
    assert "sk-ant-1234567890abcdefghij" not in redacted
    assert "REDACTED" in redacted
```

**4. Unsupported Operations:**
```python
def test_unsupported_operations_raise(adapter):
    caps = adapter.capabilities()
    
    if not caps.features.get("import_session"):
        with pytest.raises(UnsupportedOperationError):
            adapter.import_session("/tmp/transcript.json", config)
```

## Adapter Implementation Checklist

### Before Implementation

- [ ] Read this contract specification
- [ ] Check existing adapter implementations
- [ ] Identify runtime-specific quirks
- [ ] List known limitations

### During Implementation

- [ ] Implement all abstract methods
- [ ] Add secret redaction patterns
- [ ] Handle process lifecycle
- [ ] Parse runtime output
- [ ] Track session state
- [ ] Write contract tests
- [ ] Write adapter-specific tests

### After Implementation

- [ ] All contract tests pass
- [ ] Secret patterns tested
- [ ] Process cleanup verified
- [ ] Documentation written
- [ ] Limitations documented
- [ ] Integration tests added
- [ ] Smoke test performed

## Adapter-Specific Extensions

Adapters MAY provide additional methods beyond the contract, but:

1. **Document them clearly** - In adapter class docstring
2. **Don't require them** - Service layer uses only contract methods
3. **Test them separately** - Adapter-specific test class

Example:
```python
class OpenCodeAdapter(BackendAdapter):
    """OpenCode runtime adapter.
    
    Additional Features:
    - service_restart(): Restart OpenCode background daemon
    - get_config(): Get current OpenCode config
    """
    
    def service_restart(self) -> None:
        """Restart OpenCode background service."""
        # Implementation...
    
    def get_config(self) -> Dict[str, Any]:
        """Get current OpenCode configuration."""
        # Implementation...
```

## Version Compatibility

### Semantic Versioning

Adapter versions follow SemVer:

- **Major**: Breaking contract changes
- **Minor**: New capabilities added
- **Patch**: Bug fixes, no contract changes

### Runtime Version Tracking

Track tested runtime version:

```python
AdapterCapabilities(
    adapter_name="opencode",
    version="1.2.0",  # Adapter version
    tested_cli_version="2.0.0",  # Runtime version
    smoke_test_date="2025-01-15"
)
```

### Version Upgrades

When runtime version changes:

1. Test adapter with new version
2. Update `tested_cli_version`
3. Update `smoke_test_date`
4. Add new limitations if any
5. Increment adapter patch version

## Error Handling Matrix

| Error Type | Adapter Behavior | Orchestrator Action |
|-----------|------------------|---------------------|
| Unsupported backend | Raise UnsupportedOperationError | Return 400 error |
| Auth failure | Return AuthValidation(is_valid=False) | Notify user, don't fallback |
| Process crash | Log error, update status to "failed" | Mark session failed |
| Missing credential | Return AuthValidation(is_valid=False) | Request credential |
| Runtime not found | Raise RuntimeError | Alert admin |
| Unsupported operation | Raise UnsupportedOperationError | Return 501 error |

## Security Requirements

### 1. Credential Handling

**MUST:**
- Redact in all logs
- Sanitize subprocess output
- Never store in session state
- Pass via environment or keyring

**MUST NOT:**
- Log credentials
- Put in command args
- Store in files
- Return in API responses

### 2. Process Isolation

**MUST:**
- Separate process per session
- Limited environment
- Working directory restrictions
- Resource limits

**MUST NOT:**
- Share processes
- Expose host environment
- Allow directory traversal
- Run as root

### 3. Audit Trail

**MUST:**
- Log all operations
- Track session lifecycle
- Record auth attempts
- Capture errors

**MUST NOT:**
- Log secrets
- Skip error logging
- Lose audit events

## Performance Requirements

### Latency

- `capabilities()`: < 10ms (in-memory)
- `validate_auth()`: < 5s (network call)
- `start_session()`: < 10s (process spawn)
- `get_status()`: < 100ms (process check)
- `get_events()`: < 500ms (parse buffer)

### Resource Usage

- Memory: < 50MB per session (baseline)
- File descriptors: 3 per session (stdout/stderr/pipe)
- CPU: < 5% when idle
- Disk: < 10MB logs per session

### Concurrency

- Support 10+ concurrent sessions
- No global locks
- Thread-safe state tracking
- Non-blocking I/O

## Future Extensions

### Planned Features

1. **Health Checks**:
   ```python
   def health_check(self) -> AdapterHealth:
       """Check adapter health."""
       pass
   ```

2. **Metrics**:
   ```python
   def get_metrics(self) -> AdapterMetrics:
       """Get adapter performance metrics."""
       pass
   ```

3. **Session Replay**:
   ```python
   def replay_session(
       self,
       session_id: str,
       from_sequence: int
   ) -> None:
       """Replay session from sequence."""
       pass
   ```

### Breaking Changes

Future major versions MAY:
- Change method signatures
- Add required methods
- Remove deprecated features
- Rename data structures

All breaking changes MUST:
- Increment major version
- Document migration path
- Maintain compatibility for 1 version
- Provide deprecation warnings

## References

- OpenCode Documentation: https://opencode.dev
- Claude Code CLI: https://claude.ai/code
- Adapter Implementations: `src/adapters/`
- Contract Tests: `tests/contract/test_runtime_adapter.py`
