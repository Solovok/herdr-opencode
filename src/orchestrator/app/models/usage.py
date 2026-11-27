"""Usage tracking and budget models."""

from sqlalchemy import Column, String, Integer, DateTime, Text, Boolean, ForeignKey, Enum as SQLEnum, Numeric
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.db.session import Base
import enum


class UsageSource(str, enum.Enum):
    """Source of usage data."""
    OFFICIAL_API = "official_api"
    RUNTIME_METADATA = "runtime_metadata"
    LOCAL_ESTIMATE = "local_estimate"
    MANUAL = "manual"
    FREE_TIER = "free_tier"
    UNKNOWN = "unknown"


class ConfidenceStatus(str, enum.Enum):
    """Confidence level of usage data."""
    REPORTED = "reported"      # Official API data
    ESTIMATED = "estimated"    # Local estimation
    PARTIAL = "partial"        # Incomplete data
    UNKNOWN = "unknown"        # Unknown accuracy
    STALE = "stale"           # Data is outdated


class BudgetType(str, enum.Enum):
    """Budget scope."""
    GLOBAL = "global"
    PROJECT = "project"
    SESSION = "session"
    ACCOUNT = "account"
    PROVIDER = "provider"
    MODEL = "model"


class ResourceType(str, enum.Enum):
    """Type of resource being budgeted."""
    COST = "cost"
    TOKENS = "tokens"
    REQUESTS = "requests"


class ThresholdType(str, enum.Enum):
    """Budget threshold type."""
    SOFT = "soft"
    HARD = "hard"


class UsageRecord(Base):
    """Record of AI model usage."""
    __tablename__ = "usage_records"

    id = Column(String(64), primary_key=True)
    session_id = Column(String(64), ForeignKey("logical_sessions.id", ondelete="CASCADE"))
    project_id = Column(String(64), ForeignKey("projects.id", ondelete="SET NULL"))
    provider_id = Column(String(64), ForeignKey("providers.id", ondelete="SET NULL"))
    account_id = Column(String(64), ForeignKey("accounts.id", ondelete="SET NULL"))
    model_id = Column(String(128))

    # Token counts
    tokens_input = Column(Integer)
    tokens_output = Column(Integer)
    tokens_cached = Column(Integer)
    tokens_reasoning = Column(Integer)
    requests_count = Column(Integer, default=1)

    # Cost
    cost_amount = Column(Numeric(precision=12, scale=6))
    currency = Column(String(3))

    # Metadata
    source = Column(SQLEnum(UsageSource, name='usagesource', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False, default=UsageSource.UNKNOWN)
    confidence_status = Column(SQLEnum(ConfidenceStatus, name='confidencestatus', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False, default=ConfidenceStatus.UNKNOWN)

    observed_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    session = relationship("LogicalSession", foreign_keys=[session_id])
    project = relationship("Project", foreign_keys=[project_id])
    provider = relationship("Provider", foreign_keys=[provider_id])
    account = relationship("Account", foreign_keys=[account_id])


class Budget(Base):
    """Budget for controlling spending."""
    __tablename__ = "budgets"

    id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text)

    budget_type = Column(SQLEnum(BudgetType, name='budgettype', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False)
    resource_type = Column(SQLEnum(ResourceType, name='resourcetype', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False)

    # Period
    period = Column(String(16), nullable=False)  # 'day', 'week', 'month', 'lifetime'
    period_start = Column(DateTime(timezone=True))
    period_end = Column(DateTime(timezone=True))

    # Limits
    limit_amount = Column(Numeric(precision=12, scale=2), nullable=False)
    currency = Column(String(3))  # Nullable for tokens/requests

    # Thresholds (percentages)
    soft_threshold_percent = Column(Integer, default=80)
    hard_threshold_percent = Column(Integer, default=100)

    # Applies to (nullable for global)
    project_id = Column(String(64), ForeignKey("projects.id", ondelete="CASCADE"))
    account_id = Column(String(64), ForeignKey("accounts.id", ondelete="CASCADE"))
    session_id = Column(String(64), ForeignKey("logical_sessions.id", ondelete="CASCADE"))
    provider_id = Column(String(64), ForeignKey("providers.id", ondelete="CASCADE"))
    model_id = Column(String(128))

    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    project = relationship("Project", foreign_keys=[project_id])
    account = relationship("Account", foreign_keys=[account_id])
    session = relationship("LogicalSession", foreign_keys=[session_id])
    provider = relationship("Provider", foreign_keys=[provider_id])
    alerts = relationship("BudgetAlert", back_populates="budget", cascade="all, delete-orphan")


class BudgetAlert(Base):
    """Alert triggered when budget threshold reached."""
    __tablename__ = "budget_alerts"

    id = Column(String(64), primary_key=True)
    budget_id = Column(String(64), ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False)
    threshold_type = Column(SQLEnum(ThresholdType, name='thresholdtype', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False)

    spent_amount = Column(Numeric(precision=12, scale=2), nullable=False)
    limit_amount = Column(Numeric(precision=12, scale=2), nullable=False)
    percent_used = Column(Integer)

    triggered_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    budget = relationship("Budget", back_populates="alerts")


class QuotaReset(Base):
    """Audit log for quota resets."""
    __tablename__ = "quota_resets"

    id = Column(String(64), primary_key=True)
    account_id = Column(String(64), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)

    reset_at = Column(DateTime(timezone=True), nullable=False)
    tokens_used_before_reset = Column(Integer)
    requests_used_before_reset = Column(Integer)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    account = relationship("Account", back_populates="quota_resets")
