from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from typing import Optional, List, Dict, Any, Union
from app.models.core import SessionStatus


# Project schemas
class ProjectBase(BaseModel):
    name: str
    repo_url: str
    default_branch: str = "main"
    working_dir_policy: Optional[str] = Field(default=None)
    working_dir: Optional[str] = Field(default=None)
    allowed_tools: Optional[List[str]] = Field(default=None)
    instructions: Optional[str] = Field(default=None)


class ProjectCreate(ProjectBase):
    id: str


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    repo_url: Optional[str] = None
    default_branch: Optional[str] = None
    working_dir_policy: Optional[str] = None
    working_dir: Optional[str] = None
    allowed_tools: Optional[List[str]] = None
    instructions: Optional[str] = None


class ProjectResponse(ProjectBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: Optional[datetime] = None


# Machine schemas
class MachineBase(BaseModel):
    name: str
    platform: Optional[str] = None
    capabilities: Optional[Dict[str, Any]] = None
    runtime_api_url: Optional[str] = None


class MachineCreate(MachineBase):
    id: str


class MachineUpdate(BaseModel):
    online_status: Optional[bool] = None
    last_seen_at: Optional[datetime] = None


class MachineHelperUpdate(BaseModel):
    api_url: str
    token: Optional[str] = None
    credential_type: Optional[str] = None


class MachineRuntimeUpdate(BaseModel):
    """Configure the OpenCode runtime endpoint for a machine."""

    api_url: str = Field(..., description="OpenCode HTTP API base URL")
    password: Optional[str] = Field(
        None, description="Runtime basic-auth password; stored in the credential store"
    )
    credential_type: Optional[str] = Field(
        None, description="Existing credential storage type (keyring/encrypted_file)"
    )


class MachineResponse(MachineBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    online_status: bool
    last_seen_at: Optional[datetime] = None
    runtime_configured: bool = False
    helper_configured: bool = False
    created_at: datetime
    updated_at: Optional[datetime] = None


class RuntimeStatusResponse(BaseModel):
    configured: bool
    reachable: bool
    version: Optional[str] = None
    error: Optional[str] = None


# Session schemas
class SessionCreate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: str
    project_id: str
    owner_machine_id: str
    runtime_type: Optional[str] = None
    backend_id: Optional[str] = None
    provider_id: Optional[str] = None
    account_id: Optional[str] = None
    model_id: Optional[str] = None
    working_dir: Optional[str] = None
    start_runtime: bool = False
    initial_prompt: Optional[str] = None


class SessionUpdate(BaseModel):
    """Partial update for session fields."""
    model_config = ConfigDict(protected_namespaces=())

    status: Optional[SessionStatus] = None
    runtime_type: Optional[str] = None
    runtime_session_id: Optional[str] = None
    working_dir: Optional[str] = None
    herdr_workspace_id: Optional[str] = None
    herdr_pane_id: Optional[str] = None
    herdr_machine_id: Optional[str] = None
    backend_id: Optional[str] = None
    provider_id: Optional[str] = None
    account_id: Optional[str] = None
    model_id: Optional[str] = None
    transfer_id: Optional[str] = None
    transfer_target: Optional[str] = None
    transfer_initiator: Optional[str] = None
    transfer_start_time: Optional[str] = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: str
    project_id: str
    status: SessionStatus
    owner_machine_id: str
    lease_epoch: int
    generation: int = 1
    restored_from_snapshot_id: Optional[str] = None
    runtime_type: Optional[str] = None
    runtime_session_id: Optional[str] = None
    working_dir: Optional[str] = None
    herdr_workspace_id: Optional[str] = None
    herdr_pane_id: Optional[str] = None
    herdr_machine_id: Optional[str] = None
    backend_id: Optional[str] = None
    provider_id: Optional[str] = None
    account_id: Optional[str] = None
    model_id: Optional[str] = None
    transfer_id: Optional[str] = None
    transfer_target: Optional[str] = None
    transfer_initiator: Optional[str] = None
    transfer_start_time: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    last_heartbeat_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None


class SessionMessageCreate(BaseModel):
    text: str = Field(..., min_length=1)
    request_id: Optional[str] = None
    actor: Optional[str] = None


class SessionMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    text: Optional[str] = None
    runtime_message_id: Optional[str] = None
    source: str
    created_at: datetime


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    logical_session_id: str
    runtime_permission_id: str
    action: str
    resources: Optional[List[str]] = None
    status: str
    requested_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class PermissionDecisionRequest(BaseModel):
    approved: bool
    always: bool = False
    request_id: Optional[str] = None
    actor: Optional[str] = None


class FormReplyRequest(BaseModel):
    answer: Dict[str, Any]
    request_id: Optional[str] = None


class SessionSyncResponse(BaseModel):
    messages_added: int
    permissions_pending: int
    forms_pending: int
    status: SessionStatus


class SessionPauseRequest(BaseModel):
    request_id: str = Field(..., description="Idempotency key")


class SessionResumeRequest(BaseModel):
    request_id: str = Field(..., description="Idempotency key")
    machine_id: Optional[str] = Field(None, description="Machine to resume on, defaults to owner")


class SessionActivateRequest(BaseModel):
    request_id: str = Field(..., description="Idempotency key")
    target_machine_id: str


class SessionTransferRequest(BaseModel):
    request_id: str = Field(..., description="Idempotency key")
    target_machine_id: str
    transfer_id: Optional[str] = None
    transfer_runtime: bool = Field(
        False, description="Also export/import the runtime session on the target"
    )
    working_dir: Optional[str] = Field(
        None, description="Working directory on the target machine"
    )


class DeferredTransferRequest(BaseModel):
    request_id: str = Field(..., description="Idempotency key")
    target_machine_id: str
    working_dir: Optional[str] = Field(
        None, description="Working directory on the target machine"
    )
    auto_restore: Optional[bool] = Field(
        None, description="Restore automatically when the target appears"
    )


# Event schemas
class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    logical_session_id: str
    sequence: int
    event_type: str
    payload: Dict[str, Any]
    timestamp: datetime


class EventListResponse(BaseModel):
    events: List[EventResponse]
    cursor: Optional[Union[int, str]] = Field(None, description="Pagination cursor: int (sequence) for session events, str (ISO timestamp) for global events")


# Audit schemas
class AuditRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    logical_session_id: Optional[str]
    action_type: str
    actor: Optional[str]
    details: Optional[Dict[str, Any]]
    timestamp: datetime


# Health check
class HealthResponse(BaseModel):
    status: str
    timestamp: datetime
    database: str

class SnapshotResponse(BaseModel):
    """Current control-plane state for gateway reconnect reconciliation."""

    generated_at: datetime
    sessions: List[SessionResponse]
    permissions: List[PermissionResponse]

