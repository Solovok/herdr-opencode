"""Account management service."""

from typing import Optional, Tuple, List, Dict, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import structlog

from app.models.providers import Account, Provider, Backend, CredentialRef
from app.models.providers import AccountStatusType, BackendType
from credentials_lib.manager import CredentialManager
from providers_lib.base import ProviderAdapter

logger = structlog.get_logger(__name__)


class AccountManager:
    """
    Manages provider accounts, credentials, and authentication.

    Responsibilities:
    - Add/remove accounts with credential validation
    - Query balance/usage through provider adapters
    - Rotate credentials
    - Enforce no-automatic-fallback principle
    """

    def __init__(self, credential_manager: CredentialManager):
        """
        Initialize AccountManager.

        Args:
            credential_manager: CredentialManager instance for secrets
        """
        self.credential_manager = credential_manager
        self._provider_adapters: Dict[str, ProviderAdapter] = {}

    def register_provider_adapter(self, provider_name: str, adapter: ProviderAdapter):
        """Register a provider adapter."""
        self._provider_adapters[provider_name] = adapter
        logger.info("provider_adapter_registered", provider=provider_name)

    def add_account(
        self,
        db: Session,
        provider_id: int,
        backend_id: int,
        name: str,
        credential_value: str,
        credential_type: str = "api_key",
        metadata: Optional[Dict[str, Any]] = None
    ) -> Tuple[Optional[Account], Optional[str]]:
        """
        Add a new account with credential validation.

        Args:
            db: Database session
            provider_id: Provider ID
            backend_id: Backend ID
            name: Human-readable account name
            credential_value: The secret (API key, token, etc.)
            credential_type: Type of credential
            metadata: Additional metadata

        Returns:
            Tuple of (Account, error_message). Account is None if failed.
        """
        try:
            # Validate provider and backend exist
            provider = db.query(Provider).filter_by(id=provider_id).first()
            if not provider:
                return None, f"Provider {provider_id} not found"

            backend = db.query(Backend).filter_by(id=backend_id).first()
            if not backend:
                return None, f"Backend {backend_id} not found"

            # Validate backend belongs to provider
            if backend.provider_id != provider_id:
                return None, f"Backend {backend_id} does not belong to provider {provider_id}"

            # Get provider adapter
            adapter = self._provider_adapters.get(provider.name)
            if not adapter:
                return None, f"No adapter registered for provider {provider.name}"

            # Validate credential with provider
            is_valid, error = adapter.validate_credential(credential_value)
            if not is_valid:
                logger.warning(
                    "credential_validation_failed",
                    provider=provider.name,
                    error=error
                )
                return None, f"Credential validation failed: {error}"

            # Store credential securely
            cred_key = f"{provider.name}_{name}_{datetime.now(timezone.utc).timestamp()}"
            storage_info = self.credential_manager.store(
                key=cred_key,
                secret=credential_value,
                metadata=metadata
            )

            # Create credential reference
            cred_ref = CredentialRef(
                credential_type=credential_type,
                storage_type=storage_info["storage_type"],
                storage_key=storage_info["storage_key"],
                key_hint=storage_info["key_hint"],
                metadata_json=metadata or {}
            )
            db.add(cred_ref)
            db.flush()  # Get cred_ref.id

            # Create account
            account = Account(
                provider_id=provider_id,
                backend_id=backend_id,
                credential_ref_id=cred_ref.id,
                name=name,
                auth_status=AccountStatusType.ACTIVE,
                balance_status="unknown",
                last_auth_check=datetime.now(timezone.utc)
            )
            db.add(account)
            db.commit()

            logger.info(
                "account_added",
                account_id=account.id,
                provider=provider.name,
                backend=backend.name,
                auth_status="active"
            )

            return account, None

        except Exception as e:
            db.rollback()
            error_msg = str(e)
            # Sanitize error to remove secrets
            if credential_value and len(credential_value) > 8:
                error_msg = error_msg.replace(credential_value, "***REDACTED***")
            logger.error("add_account_failed", error=error_msg)
            return None, f"Failed to add account: {error_msg}"

    def get_account_balance(
        self,
        db: Session,
        account_id: int
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Query account balance through provider adapter.

        Args:
            db: Database session
            account_id: Account ID

        Returns:
            Tuple of (balance_info, error_message)
            balance_info contains: balance, currency, usage, quotas, source, timestamp
        """
        try:
            account = db.query(Account).filter_by(id=account_id).first()
            if not account:
                return None, "Account not found"

            provider = account.provider
            adapter = self._provider_adapters.get(provider.name)
            if not adapter:
                return None, f"No adapter for provider {provider.name}"

            # Get credential
            cred_ref = account.credential_ref
            credential = self.credential_manager.get(
                cred_ref.storage_type,
                cred_ref.storage_key
            )
            if not credential:
                return None, "Credential not found in storage"

            # Query balance through adapter
            balance_info = adapter.get_balance(credential)

            # Update account balance status
            if balance_info:
                account.balance_status = balance_info.get("balance", "unknown")
                account.balance_currency = balance_info.get("currency")
                account.last_balance_check = datetime.now(timezone.utc)
                db.commit()

            return balance_info, None

        except Exception as e:
            error_msg = str(e)
            logger.error("get_balance_failed", account_id=account_id, error=error_msg)
            return None, f"Failed to get balance: {error_msg}"

    def rotate_credential(
        self,
        db: Session,
        account_id: int,
        new_credential: str
    ) -> Tuple[bool, Optional[str]]:
        """
        Rotate account credential.

        Args:
            db: Database session
            account_id: Account ID
            new_credential: New credential value

        Returns:
            Tuple of (success, error_message)
        """
        try:
            account = db.query(Account).filter_by(id=account_id).first()
            if not account:
                return False, "Account not found"

            provider = account.provider
            adapter = self._provider_adapters.get(provider.name)
            if not adapter:
                return False, f"No adapter for provider {provider.name}"

            # Validate new credential
            is_valid, error = adapter.validate_credential(new_credential)
            if not is_valid:
                return False, f"New credential validation failed: {error}"

            # Rotate in storage
            cred_ref = account.credential_ref
            storage_info = self.credential_manager.rotate(
                cred_ref.storage_type,
                cred_ref.storage_key,
                new_credential
            )

            # Update hint
            cred_ref.key_hint = storage_info["key_hint"]
            cred_ref.rotated_at = datetime.now(timezone.utc)

            account.last_auth_check = datetime.now(timezone.utc)
            account.auth_status = AccountStatusType.ACTIVE

            db.commit()

            logger.info("credential_rotated", account_id=account_id)
            return True, None

        except Exception as e:
            db.rollback()
            error_msg = str(e)
            if new_credential and len(new_credential) > 8:
                error_msg = error_msg.replace(new_credential, "***REDACTED***")
            logger.error("rotate_credential_failed", account_id=account_id, error=error_msg)
            return False, f"Failed to rotate credential: {error_msg}"

    def delete_account(
        self,
        db: Session,
        account_id: int
    ) -> Tuple[bool, Optional[str]]:
        """
        Delete an account and its credential.

        Args:
            db: Database session
            account_id: Account ID

        Returns:
            Tuple of (success, error_message)
        """
        try:
            account = db.query(Account).filter_by(id=account_id).first()
            if not account:
                return False, "Account not found"

            cred_ref = account.credential_ref

            # Delete credential from storage
            self.credential_manager.delete(
                cred_ref.storage_type,
                cred_ref.storage_key
            )

            # Delete from database
            db.delete(account)
            db.delete(cred_ref)
            db.commit()

            logger.info("account_deleted", account_id=account_id)
            return True, None

        except Exception as e:
            db.rollback()
            logger.error("delete_account_failed", account_id=account_id, error=str(e))
            return False, f"Failed to delete account: {str(e)}"

    def list_accounts(
        self,
        db: Session,
        provider_id: Optional[int] = None
    ) -> List[Account]:
        """
        List accounts, optionally filtered by provider.

        Args:
            db: Database session
            provider_id: Optional provider filter

        Returns:
            List of Account objects
        """
        query = db.query(Account)
        if provider_id is not None:
            query = query.filter_by(provider_id=provider_id)
        return query.all()
