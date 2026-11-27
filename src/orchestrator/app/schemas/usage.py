"""Pydantic schemas for usage tracking and budgets."""

from pydantic import BaseModel, Field, field_validator, ConfigDict
from typing import Optional
from datetime import datetime
from decimal import Decimal


class UsageRecordCreate(BaseModel):
    """Create usage record."""
    model_config = ConfigDict(protected_namespaces=())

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

    cost_amount: Optional[Decimal] = None
    currency: Optional[str] = None

    source: str = "unknown"
    confidence_status: str = "unknown"
    observed_at: datetime

    @field_validator('tokens_input', 'tokens_output', 'tokens_cached', 'tokens_reasoning', mode='before')
    @classmethod
    def validate_tokens(cls, v):
        """Ensure tokens are None or non-negative."""
        if v is not None and v < 0:
            raise ValueError("Token counts must be non-negative")
        return v


class UsageRecordResponse(BaseModel):
    """Usage record response."""
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: str
    session_id: Optional[str]
    project_id: Optional[str]
    provider_id: Optional[str]
    account_id: Optional[str]
    model_id: Optional[str]

    tokens_input: Optional[int]
    tokens_output: Optional[int]
    tokens_cached: Optional[int]
    tokens_reasoning: Optional[int]
    requests_count: int

    cost_amount: Optional[Decimal]
    currency: Optional[str]

    source: str
    confidence_status: str
    observed_at: datetime
    created_at: datetime


class UsageSummary(BaseModel):
    """Aggregated usage summary."""
    total_tokens: Optional[int] = None
    total_cost: Optional[Decimal] = None
    currency: Optional[str] = None
    total_requests: int = 0
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    by_provider: dict = Field(default_factory=dict)
    by_model: dict = Field(default_factory=dict)
    by_day: dict = Field(default_factory=dict)


class BudgetCreate(BaseModel):
    """Create budget."""
    name: str
    description: Optional[str] = None
    budget_type: str  # 'global', 'project', 'session', 'account'
    resource_type: str  # 'cost', 'tokens', 'requests'

    period: str  # 'day', 'week', 'month', 'lifetime'
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None

    limit_amount: Decimal
    currency: Optional[str] = None

    soft_threshold_percent: int = 80
    hard_threshold_percent: int = 100

    project_id: Optional[str] = None
    account_id: Optional[str] = None
    session_id: Optional[str] = None
    provider_id: Optional[str] = None
    model_id: Optional[str] = None

    @field_validator('soft_threshold_percent', 'hard_threshold_percent')
    @classmethod
    def validate_thresholds(cls, v):
        """Thresholds must be between 1 and 100."""
        if not 1 <= v <= 100:
            raise ValueError("Threshold must be between 1 and 100")
        return v


class BudgetUpdate(BaseModel):
    """Update budget."""
    name: Optional[str] = None
    description: Optional[str] = None
    limit_amount: Optional[Decimal] = None
    soft_threshold_percent: Optional[int] = None
    hard_threshold_percent: Optional[int] = None
    is_active: Optional[bool] = None


class BudgetResponse(BaseModel):
    """Budget response."""
    id: str
    name: str
    description: Optional[str]
    budget_type: str
    resource_type: str

    period: str
    period_start: Optional[datetime]
    period_end: Optional[datetime]

    limit_amount: Decimal
    currency: Optional[str]

    soft_threshold_percent: int
    hard_threshold_percent: int

    project_id: Optional[str]
    account_id: Optional[str]
    session_id: Optional[str]
    provider_id: Optional[str]
    model_id: Optional[str]

    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class BudgetStatus(BaseModel):
    """Budget status with current usage."""
    budget: BudgetResponse
    spent_amount: Decimal
    reserved_amount: Decimal = Decimal(0)
    remaining_amount: Decimal
    percent_used: int
    is_soft_threshold_exceeded: bool
    is_hard_threshold_exceeded: bool
    last_checked_at: datetime


class BudgetAlertResponse(BaseModel):
    """Budget alert response."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    budget_id: str
    threshold_type: str
    spent_amount: Decimal
    limit_amount: Decimal
    percent_used: Optional[int]
    triggered_at: datetime
    resolved_at: Optional[datetime]


class QuotaStatus(BaseModel):
    """Current quota status for an account."""
    account_id: str
    quota_type: str  # 'tokens', 'requests', 'none'
    quota_limit: Optional[int]
    quota_used: int
    quota_remaining: Optional[int]
    quota_period: Optional[str]
    quota_reset_at: Optional[datetime]
    percent_used: Optional[int]


class QuotaResetResponse(BaseModel):
    """Quota reset audit log."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    account_id: str
    reset_at: datetime
    tokens_used_before_reset: Optional[int]
    requests_used_before_reset: Optional[int]
    created_at: datetime
