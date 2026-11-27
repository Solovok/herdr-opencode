"""Provider, Account, Backend and Credential models."""

from sqlalchemy import Column, String, Integer, DateTime, Text, Boolean, ForeignKey, Enum as SQLEnum, Float, JSON
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator
from app.db.session import Base
import enum


class JSONType(TypeDecorator):
    """JSON type that uses JSONB on PostgreSQL and JSON elsewhere."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        else:
            return dialect.type_descriptor(JSON())


class BackendType(str, enum.Enum):
    """Backend access types."""
    API = "api"
    SUBSCRIPTION_CLI = "subscription_cli"


class AccountStatusType(str, enum.Enum):
    """Account overall status."""
    ACTIVE = "active"
    PAUSED = "paused"
    EXHAUSTED = "exhausted"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class AuthStatus(str, enum.Enum):
    """Account authentication status."""
    ACTIVE = "active"
    NEEDS_AUTH = "needs_auth"
    DISABLED = "disabled"
    RATE_LIMITED = "rate_limited"
    UNKNOWN = "unknown"


class BalanceSource(str, enum.Enum):
    """Source of balance/usage data."""
    OFFICIAL_API = "official_api"
    RUNTIME_METADATA = "runtime_metadata"
    LOCAL_ESTIMATE = "local_estimate"
    MANUAL = "manual"
    UNKNOWN = "unknown"


class QuotaType(str, enum.Enum):
    """Type of quota limitation."""
    TOKENS = "tokens"
    REQUESTS = "requests"
    NONE = "none"


class QuotaPeriod(str, enum.Enum):
    """Quota reset period."""
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    LIFETIME = "lifetime"


class PricingType(str, enum.Enum):
    """Account pricing model."""
    FREE = "free"
    PAID = "paid"
    MIXED = "mixed"


class Provider(Base):
    """AI model provider (Anthropic, OpenAI, etc)."""
    __tablename__ = "providers"

    id = Column(String(64), primary_key=True)  # e.g., "anthropic", "openai"
    name = Column(String(128), nullable=False)
    display_name = Column(String(255), nullable=False)
    auth_method = Column(String(64), nullable=False)  # "api_key", "oauth", etc.
    base_url = Column(String(512))
    docs_url = Column(String(512))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    backends = relationship("Backend", back_populates="provider", cascade="all, delete-orphan")
    accounts = relationship("Account", back_populates="provider", cascade="all, delete-orphan")


class Backend(Base):
    """Provider backend (API, CLI, etc)."""
    __tablename__ = "backends"

    id = Column(String(64), primary_key=True)
    provider_id = Column(String(64), ForeignKey("providers.id", ondelete="CASCADE"), nullable=False)
    backend_type = Column(SQLEnum(BackendType, name='backendtype', create_type=False, values_callable=lambda x: [e.value for e in x]), nullable=False)
    name = Column(String(128), nullable=False)
    description = Column(Text)

    # Capabilities
    supports_streaming = Column(Boolean, default=True)
    supports_tools = Column(Boolean, default=True)
    supports_vision = Column(Boolean, default=False)

    # Configuration
    config = Column(JSONType)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    provider = relationship("Provider", back_populates="backends")
    accounts = relationship("Account", back_populates="backend")



class Account(Base):
    """Account with a provider (billing scope)."""
    __tablename__ = "accounts"

    id = Column(String(64), primary_key=True)
    provider_id = Column(String(64), ForeignKey("providers.id", ondelete="CASCADE"), nullable=False)
    backend_id = Column(String(64), ForeignKey("backends.id", ondelete="RESTRICT"), nullable=False)
    label = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    account_metadata = Column("metadata", JSONType)

    # Quota fields (for free/limited accounts)
    quota_type = Column(SQLEnum(QuotaType, name='quotatype', create_type=False, values_callable=lambda x: [e.value for e in x]), default=QuotaType.NONE)
    quota_tokens_limit = Column(Integer)
    quota_requests_limit = Column(Integer)
    quota_period = Column(SQLEnum(QuotaPeriod, name='quotaperiod', create_type=False, values_callable=lambda x: [e.value for e in x]))
    quota_reset_at = Column(DateTime(timezone=True))
    pricing_type = Column(SQLEnum(PricingType, name='pricingtype', create_type=False, values_callable=lambda x: [e.value for e in x]), default=PricingType.PAID, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    provider = relationship("Provider", back_populates="accounts")
    backend = relationship("Backend", back_populates="accounts")
    credential_refs = relationship("CredentialRef", back_populates="account", cascade="all, delete-orphan")
    quota_resets = relationship("QuotaReset", back_populates="account", cascade="all, delete-orphan")


class CredentialRef(Base):
    """Reference to stored credential (not the secret itself)."""
    __tablename__ = "credential_refs"

    id = Column(String(64), primary_key=True)
    account_id = Column(String(64), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)

    # Storage location
    storage_type = Column(String(64), nullable=False)  # "keyring", "encrypted_file", "vault"
    storage_key = Column(String(512), nullable=False)  # Key/path in storage

    # Metadata (NO SECRET VALUES)
    hint = Column(String(128))  # Key hint for identification

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    rotated_at = Column(DateTime(timezone=True))

    # Relationships
    account = relationship("Account", back_populates="credential_refs")
