from sqlalchemy import Column, String, Integer, BigInteger, DateTime, Text, Boolean, ForeignKey, Enum as SQLEnum, JSON, UniqueConstraint
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.db.session import Base
import enum


class SessionStatus(str, enum.Enum):
    """Logical session states."""
    CREATED = "created"
    READY = "ready"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    WAITING_PERMISSION = "waiting_permission"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TRANSFER_PREPARING = "transfer_preparing"
    TRANSFER_VALIDATING = "transfer_validating"
    TRANSFER_COMMITTED = "transfer_committed"


class Project(Base):
    __tablename__ = "projects"

    id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    repo_url = Column(String(512), nullable=False)
    default_branch = Column(String(128), default="main")
    working_dir_policy = Column(Text)
    working_dir = Column(String(512))
    allowed_tools = Column(JSON)  # JSON array
    instructions = Column(Text)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    sessions = relationship("LogicalSession", back_populates="project")


class Machine(Base):
    __tablename__ = "machines"

    id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    platform = Column(String(64))
    capabilities = Column(JSON)  # JSON object
    online_status = Column(Boolean, default=False)
    last_seen_at = Column(DateTime(timezone=True))

    # Runtime control endpoint (OpenCode HTTP API over Tailscale)
    runtime_api_url = Column(String(512))
    runtime_credential_type = Column(String(32))
    runtime_credential_key = Column(String(255))

    # Machine-side helper for Herdr panes and filesystem operations.
    helper_api_url = Column(String(512))
    helper_credential_type = Column(String(32))
    helper_credential_key = Column(String(255))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    @property
    def runtime_configured(self) -> bool:
        return bool(self.runtime_api_url and self.runtime_credential_key)

    @property
    def helper_configured(self) -> bool:
        return bool(self.helper_api_url and self.helper_credential_key)

    # Relationships
    owned_sessions = relationship("LogicalSession", back_populates="owner_machine")


class LogicalSession(Base):
    __tablename__ = "logical_sessions"

    id = Column(String(64), primary_key=True)
    project_id = Column(String(64), ForeignKey("projects.id"), nullable=False)
    status = Column(SQLEnum(SessionStatus, name='sessionstatus', create_type=False, values_callable=lambda x: [e.value for e in x]), default=SessionStatus.CREATED, nullable=False)

    # Lease management
    owner_machine_id = Column(String(64), ForeignKey("machines.id"), nullable=False)
    lease_epoch = Column(Integer, default=0, nullable=False)
    generation = Column(Integer, default=1, server_default="1", nullable=False)
    restored_from_snapshot_id = Column(String(64))

    # Runtime info
    runtime_type = Column(String(64))  # "opencode", "claude_code_cli"
    runtime_session_id = Column(String(128))
    working_dir = Column(String(512))
    runtime_last_message_id = Column(String(128))

    # Herdr pane bound to this logical session.
    herdr_workspace_id = Column(String(64))
    herdr_pane_id = Column(String(64))
    herdr_machine_id = Column(String(64))

    # Provider/Backend/Model (will be foreign keys in phase 6)
    backend_id = Column(String(64))
    provider_id = Column(String(64))
    account_id = Column(String(64))
    model_id = Column(String(128))

    # Transfer metadata
    transfer_id = Column(String(128))
    transfer_target = Column(String(64))
    transfer_initiator = Column(String(64))
    transfer_start_time = Column(String(64))

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    last_heartbeat_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    archived_at = Column(DateTime(timezone=True))

    # Relationships
    project = relationship("Project", back_populates="sessions")
    owner_machine = relationship("Machine", back_populates="owned_sessions")
    events = relationship("Event", back_populates="session", order_by="Event.sequence")
    audit_records = relationship("AuditRecord", back_populates="session")
    snapshots = relationship(
        "SessionSnapshot",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="SessionSnapshot.created_at",
    )
    deferred_restores = relationship(
        "DeferredRestore",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="DeferredRestore.created_at",
    )


class SessionSnapshot(Base):
    """Portable, machine-independent snapshot of a session transcript."""

    __tablename__ = "session_snapshots"

    id = Column(String(64), primary_key=True)
    logical_session_id = Column(
        String(64),
        ForeignKey("logical_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    created_by = Column(String(64))
    source_machine_id = Column(String(64))
    source_runtime_session_id = Column(String(128))
    project_id = Column(String(64))
    working_dir = Column(String(512))
    git_branch = Column(String(255))
    git_commit = Column(String(64))
    git_dirty = Column(Boolean, default=False)
    model_id = Column(String(128))
    provider_id = Column(String(64))
    format_version = Column(Integer, default=1)
    fidelity = Column(String(16), default="full")
    message_count = Column(Integer, default=0)
    size_bytes = Column(BigInteger, default=0)
    sha256 = Column(String(64))
    artifact_path = Column(String(1024))
    secrets_redacted = Column(Integer, default=0)
    vault_ref = Column(JSON)

    session = relationship("LogicalSession", back_populates="snapshots")


class DeferredRestore(Base):
    """A snapshot waiting for its target machine to become available."""

    __tablename__ = "deferred_restores"

    id = Column(String(64), primary_key=True)
    logical_session_id = Column(
        String(64),
        ForeignKey("logical_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_id = Column(
        String(64),
        ForeignKey("session_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_machine_id = Column(String(64), nullable=False)
    target_dir = Column(String(512))
    state = Column(String(16), default="pending", nullable=False, index=True)
    auto_restore = Column(Boolean, default=True, nullable=False)
    requested_by = Column(String(64))
    attempts = Column(Integer, default=0, nullable=False)
    last_attempt_at = Column(DateTime(timezone=True))
    next_attempt_at = Column(DateTime(timezone=True), index=True)
    last_error = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    completed_at = Column(DateTime(timezone=True))
    cancelled_at = Column(DateTime(timezone=True))

    session = relationship("LogicalSession", back_populates="deferred_restores")


class Event(Base):
    """Transactional outbox for events."""
    __tablename__ = "events"

    event_id = Column(String(64), primary_key=True)
    logical_session_id = Column(String(64), ForeignKey("logical_sessions.id"), nullable=False)
    sequence = Column(Integer, nullable=False)
    event_type = Column(String(128), nullable=False)
    payload = Column(JSON, nullable=False)  # JSON
    timestamp = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    session = relationship("LogicalSession", back_populates="events")

    __table_args__ = (
        # Unique sequence per session
        # Index for cursor-based pagination
    )


class SessionMessage(Base):
    """Message exchanged with the runtime session."""

    __tablename__ = "session_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    logical_session_id = Column(
        String(64), ForeignKey("logical_sessions.id"), nullable=False, index=True
    )
    role = Column(String(64), nullable=False)
    text = Column(Text)
    runtime_message_id = Column(String(128), index=True)
    source = Column(String(32), nullable=False, default="runtime")
    extra = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "logical_session_id",
            "runtime_message_id",
            name="uq_session_message_runtime",
        ),
    )


class PermissionRequest(Base):
    """Permission request received from the runtime."""

    __tablename__ = "permission_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    logical_session_id = Column(
        String(64), ForeignKey("logical_sessions.id"), nullable=False, index=True
    )
    runtime_permission_id = Column(String(128), nullable=False, index=True)
    action = Column(String(255), nullable=False)
    resources = Column(JSON)
    extra = Column(JSON)
    status = Column(String(64), nullable=False, default="pending", index=True)
    request_id = Column(String(128), index=True)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True))
    decided_by = Column(String(128))
    expires_at = Column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "logical_session_id",
            "runtime_permission_id",
            name="uq_permission_runtime",
        ),
    )


class AuditRecord(Base):
    """Audit log for critical actions."""
    __tablename__ = "audit_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    logical_session_id = Column(String(64), ForeignKey("logical_sessions.id"))
    action_type = Column(String(128), nullable=False)
    actor = Column(String(255))  # machine_id or user_id
    details = Column(JSON)  # JSON, secrets redacted
    timestamp = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    session = relationship("LogicalSession", back_populates="audit_records")
