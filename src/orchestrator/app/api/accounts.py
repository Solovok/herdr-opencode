"""Account management API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime

from app.db.session import get_db
from app.services.account_manager import AccountManager
from app.models.providers import Account, Provider, Backend
from app.core.logging import get_logger
from credentials_lib.manager import CredentialManager

logger = get_logger(__name__)
router = APIRouter(prefix="/accounts", tags=["accounts"])


# Global instances (TODO: move to dependency injection)
_credential_manager = None
_account_manager = None


def get_credential_manager() -> CredentialManager:
    """Get or create CredentialManager instance."""
    global _credential_manager
    if _credential_manager is None:
        _credential_manager = CredentialManager()
    return _credential_manager


def get_account_manager(
    cred_manager: CredentialManager = Depends(get_credential_manager)
) -> AccountManager:
    """Get or create AccountManager instance."""
    global _account_manager
    if _account_manager is None:
        _account_manager = AccountManager(cred_manager)
    return _account_manager


# Request/Response schemas

class AccountCreateRequest(BaseModel):
    """Request to add a new account."""
    provider_id: int = Field(..., description="Provider ID from /providers")
    backend_id: int = Field(..., description="Backend ID from /providers/{id}/backends")
    name: str = Field(..., description="Human-readable account name")
    credential: str = Field(..., description="API key or token")
    credential_type: str = Field(default="api_key", description="Type of credential")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")

    # Quota fields (for free/limited accounts)
    quota_type: Optional[str] = Field(None, description="'tokens', 'requests', or 'none'")
    quota_tokens_limit: Optional[int] = Field(None, description="Token quota limit")
    quota_requests_limit: Optional[int] = Field(None, description="Request quota limit")
    quota_period: Optional[str] = Field(None, description="'hourly', 'daily', 'weekly', 'monthly', 'lifetime'")
    pricing_type: str = Field(default="paid", description="'free', 'paid', or 'mixed'")


class AccountResponse(BaseModel):
    """Account information (NO SECRETS)."""
    id: int
    provider_id: int
    backend_id: int
    name: str
    auth_status: str
    balance_status: Optional[str]
    balance_currency: Optional[str]
    last_auth_check: Optional[datetime]
    last_balance_check: Optional[datetime]
    key_hint: str

    # Quota fields
    quota_type: Optional[str] = None
    quota_tokens_limit: Optional[int] = None
    quota_requests_limit: Optional[int] = None
    quota_period: Optional[str] = None
    quota_reset_at: Optional[datetime] = None
    pricing_type: str = "paid"

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BalanceInfoResponse(BaseModel):
    """Balance information."""
    balance: Optional[str]
    currency: Optional[str]
    usage: Optional[Dict[str, Any]]
    quotas: Optional[Dict[str, Any]]
    source: str
    timestamp: datetime


class CredentialRotateRequest(BaseModel):
    """Request to rotate credential."""
    new_credential: str = Field(..., description="New API key or token")


# Endpoints

@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(
    request: AccountCreateRequest,
    db: Session = Depends(get_db),
    account_manager: AccountManager = Depends(get_account_manager)
):
    """
    Add a new provider account with credential.

    The credential is validated against the provider before storing.
    Secrets are stored in system keyring or encrypted file, never in database.
    """
    account, error = account_manager.add_account(
        db=db,
        provider_id=request.provider_id,
        backend_id=request.backend_id,
        name=request.name,
        credential_value=request.credential,
        credential_type=request.credential_type,
        metadata=request.metadata
    )

    if not account:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error
        )

    return AccountResponse(
        id=account.id,
        provider_id=account.provider_id,
        backend_id=account.backend_id,
        name=account.name,
        auth_status=account.auth_status.value,
        balance_status=account.balance_status,
        balance_currency=account.balance_currency,
        last_auth_check=account.last_auth_check,
        last_balance_check=account.last_balance_check,
        key_hint=account.credential_ref.key_hint,
        created_at=account.created_at,
        updated_at=account.updated_at
    )


@router.get("", response_model=List[AccountResponse])
def list_accounts(
    provider_id: Optional[int] = None,
    db: Session = Depends(get_db),
    account_manager: AccountManager = Depends(get_account_manager)
):
    """
    List all accounts, optionally filtered by provider.

    Returns account metadata without secrets.
    """
    accounts = account_manager.list_accounts(db, provider_id=provider_id)

    return [
        AccountResponse(
            id=acc.id,
            provider_id=acc.provider_id,
            backend_id=acc.backend_id,
            name=acc.name,
            auth_status=acc.auth_status.value,
            balance_status=acc.balance_status,
            balance_currency=acc.balance_currency,
            last_auth_check=acc.last_auth_check,
            last_balance_check=acc.last_balance_check,
            key_hint=acc.credential_ref.key_hint,
            created_at=acc.created_at,
            updated_at=acc.updated_at
        )
        for acc in accounts
    ]


@router.get("/{account_id}", response_model=AccountResponse)
def get_account(
    account_id: int,
    db: Session = Depends(get_db)
):
    """Get account by ID."""
    account = db.query(Account).filter_by(id=account_id).first()
    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found"
        )

    return AccountResponse(
        id=account.id,
        provider_id=account.provider_id,
        backend_id=account.backend_id,
        name=account.name,
        auth_status=account.auth_status.value,
        balance_status=account.balance_status,
        balance_currency=account.balance_currency,
        last_auth_check=account.last_auth_check,
        last_balance_check=account.last_balance_check,
        key_hint=account.credential_ref.key_hint,
        created_at=account.created_at,
        updated_at=account.updated_at
    )


@router.get("/{account_id}/balance", response_model=BalanceInfoResponse)
def get_account_balance(
    account_id: int,
    db: Session = Depends(get_db),
    account_manager: AccountManager = Depends(get_account_manager)
):
    """
    Query account balance through provider adapter.

    Returns current balance, usage, and quotas if available.
    Unknown values are marked as "unknown", never assumed to be zero.
    """
    balance_info, error = account_manager.get_account_balance(db, account_id)

    if not balance_info:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error
        )

    return BalanceInfoResponse(**balance_info)


@router.post("/{account_id}/rotate", response_model=AccountResponse)
def rotate_credential(
    account_id: int,
    request: CredentialRotateRequest,
    db: Session = Depends(get_db),
    account_manager: AccountManager = Depends(get_account_manager)
):
    """
    Rotate account credential.

    The new credential is validated before replacing the old one.
    """
    success, error = account_manager.rotate_credential(
        db=db,
        account_id=account_id,
        new_credential=request.new_credential
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error
        )

    # Return updated account
    account = db.query(Account).filter_by(id=account_id).first()
    return AccountResponse(
        id=account.id,
        provider_id=account.provider_id,
        backend_id=account.backend_id,
        name=account.name,
        auth_status=account.auth_status.value,
        balance_status=account.balance_status,
        balance_currency=account.balance_currency,
        last_auth_check=account.last_auth_check,
        last_balance_check=account.last_balance_check,
        key_hint=account.credential_ref.key_hint,
        created_at=account.created_at,
        updated_at=account.updated_at
    )


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: int,
    db: Session = Depends(get_db),
    account_manager: AccountManager = Depends(get_account_manager)
):
    """
    Delete an account and its credential.

    This permanently removes the credential from storage.
    """
    success, error = account_manager.delete_account(db, account_id)

    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error
        )

    return None
