"""Pydantic models mirroring the Orchestrator API responses.

Keep this file aligned with ``src/orchestrator/app/schemas``. Contract tests
exercise the real API to catch drift.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


# Enums

class SessionStatus(str, Enum):
    """Session status."""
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


class BudgetType(str, Enum):
    """Budget type."""
    GLOBAL = "global"
    PROJECT = "project"
    SESSION = "session"
    ACCOUNT = "account"


class ResourceType(str, Enum):
    """Resource type for budgets."""
    COST = "cost"
    TOKENS = "tokens"
    REQUESTS = "requests"


class BaseResponse(BaseModel):
    """Base response model."""
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())


# Projects

class ProjectCreateRequest(BaseModel):
    id: str
    name: str
    repo_url: str
    default_branch: str = "main"
    working_dir_policy: Optional[str] = None
    working_dir: Optional[str] = None
    allowed_tools: Optional[list[str]] = None
    instructions: Optional[str] = None


class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = None
    repo_url: Optional[str] = None
    default_branch: Optional[str] = None
    working_dir_policy: Optional[str] = None
    working_dir: Optional[str] = None
    allowed_tools: Optional[list[str]] = None
    instructions: Optional[str] = None


class ProjectResponse(BaseResponse):
    id: str
    name: str
    repo_url: str
    default_branch: str = "main"
    working_dir_policy: Optional[str] = None
    working_dir: Optional[str] = None
    allowed_tools: Optional[list[str]] = None
    instructions: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


# Machines

class MachineResponse(BaseResponse):
    id: str
    name: str
    platform: Optional[str] = None
    capabilities: Optional[dict[str, Any]] = None
    online_status: bool
    last_seen_at: Optional[datetime] = None
    runtime_api_url: Optional[str] = None
    runtime_configured: bool = False
    helper_configured: bool = False
    created_at: datetime
    updated_at: Optional[datetime] = None


# Sessions

class SessionResponse(BaseResponse):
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


class SessionMessageResponse(BaseResponse):
    id: int
    role: str
    text: Optional[str] = None
    runtime_message_id: Optional[str] = None
    source: str
    created_at: datetime


class PermissionResponse(BaseResponse):
    id: int
    logical_session_id: str
    runtime_permission_id: str
    action: str
    resources: Optional[list[str]] = None
    status: str
    requested_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class SessionSyncResponse(BaseModel):
    messages_added: int
    permissions_pending: int
    forms_pending: int
    status: SessionStatus


# Usage

class UsageRecordResponse(BaseResponse):
    id: str
    session_id: Optional[str] = None
    project_id: Optional[str] = None
    provider_id: Optional[str] = None
    account_id: Optional[str] = None
    model_id: Optional[str] = None
    tokens_input: Optional[int] = None
    tokens_output: Optional[int] = None
    tokens_cached: Optional[int] = None
    tokens_reasoning: Optional[int] = None
    requests_count: int = 1
    cost_amount: Optional[float] = None
    currency: Optional[str] = None
    source: str
    confidence_status: str
    observed_at: datetime
    created_at: datetime


class UsageSummaryResponse(BaseModel):
    total_tokens: Optional[int] = None
    total_cost: Optional[float] = None
    currency: Optional[str] = None
    total_requests: int = 0
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    by_provider: dict[str, Any] = Field(default_factory=dict)
    by_model: dict[str, Any] = Field(default_factory=dict)
    by_day: dict[str, Any] = Field(default_factory=dict)


class BudgetResponse(BaseResponse):
    id: str
    name: str
    description: Optional[str] = None
    budget_type: str
    resource_type: str
    period: str
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    limit_amount: float
    currency: Optional[str] = None
    soft_threshold_percent: int
    hard_threshold_percent: int
    project_id: Optional[str] = None
    account_id: Optional[str] = None
    session_id: Optional[str] = None
    provider_id: Optional[str] = None
    model_id: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime] = None


class BudgetStatusResponse(BaseModel):
    budget: BudgetResponse
    spent_amount: float
    reserved_amount: float = 0.0
    remaining_amount: float
    percent_used: int
    is_soft_threshold_exceeded: bool
    is_hard_threshold_exceeded: bool
    last_checked_at: datetime


class QuotaStatusResponse(BaseModel):
    account_id: str
    quota_type: str
    quota_limit: Optional[int] = None
    quota_used: int
    quota_remaining: Optional[int] = None
    quota_period: Optional[str] = None
    quota_reset_at: Optional[datetime] = None
    percent_used: Optional[int] = None


# Events

class EventResponse(BaseResponse):
    event_id: str
    logical_session_id: str
    sequence: int
    event_type: str
    timestamp: datetime
    payload: dict[str, Any]


class EventListResponse(BaseModel):
    events: list[EventResponse]
    cursor: Optional[Union[int, str]] = None


# Request bodies

class SessionActionRequest(BaseModel):
    request_id: str


class MessageRequest(BaseModel):
    text: str
    request_id: Optional[str] = None
    actor: Optional[str] = None


class PermissionDecisionRequest(BaseModel):
    approved: bool
    always: bool = False
    request_id: Optional[str] = None
    actor: Optional[str] = None


class TransferRequest(BaseModel):
    request_id: str
    target_machine_id: str
    transfer_runtime: bool = False
    working_dir: Optional[str] = None


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: str
    project_id: str
    owner_machine_id: str
    runtime_type: Optional[str] = "opencode"
    provider_id: Optional[str] = None
    model_id: Optional[str] = None
    working_dir: Optional[str] = None
    start_runtime: bool = True
    initial_prompt: Optional[str] = None


class CreateBudgetRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    name: str
    description: Optional[str] = None
    budget_type: str
    resource_type: str
    period: str = "month"
    limit_amount: float
    currency: Optional[str] = "USD"
    soft_threshold_percent: int = 80
    hard_threshold_percent: int = 100
    project_id: Optional[str] = None
    account_id: Optional[str] = None
    session_id: Optional[str] = None
    provider_id: Optional[str] = None
    model_id: Optional[str] = None
