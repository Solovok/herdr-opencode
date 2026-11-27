"""Secure credential storage and retrieval."""

import os
import re
import json
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime, timezone
import structlog

logger = structlog.get_logger(__name__)


class SecretMaskingError(Exception):
    """Raised when a secret might be exposed."""
    pass


class CredentialManager:
    """
    Manages secure credential storage using system keyring with encrypted file fallback.

    Principles:
    - Secrets never in Git, logs, database, transcript, or events
    - Automatic masking in error messages
    - Support rotation without changing account ID
    """

    def __init__(self, fallback_dir: Optional[Path] = None):
        """
        Initialize credential manager.

        Args:
            fallback_dir: Directory for encrypted file storage fallback.
                         Defaults to ~/.config/herdr-opencode/credentials/
        """
        self.fallback_dir = fallback_dir or Path.home() / ".config" / "herdr-opencode" / "credentials"
        self.fallback_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Try to import keyring
        self.keyring_available = False
        try:
            import keyring
            self.keyring = keyring
            self.keyring_available = True
            logger.info("credential_manager_initialized", backend="keyring")
        except ImportError:
            logger.warning("keyring_not_available", fallback="encrypted_file")
            self.keyring = None

    def store(
        self,
        key: str,
        secret: str,
        storage_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, str]:
        """
        Store a credential securely.

        Args:
            key: Unique identifier for the credential
            secret: The secret value (API key, token, etc.)
            storage_type: Force "keyring" or "encrypted_file", or None for auto
            metadata: Additional metadata (non-secret) to store alongside

        Returns:
            Dict with storage_type and storage_key

        Raises:
            ValueError: If key or secret is empty
            SecretMaskingError: If storage fails
        """
        if not key or not secret:
            raise ValueError("Key and secret must not be empty")

        # Mask secret in all subsequent logging
        masked_secret = self._mask_value(secret)

        # Determine storage backend
        use_keyring = (storage_type == "keyring" and self.keyring_available) or \
                      (storage_type is None and self.keyring_available)

        try:
            if use_keyring:
                self._store_keyring(key, secret, metadata)
                storage_key = key
                actual_storage = "keyring"
            else:
                storage_key = self._store_file(key, secret, metadata)
                actual_storage = "encrypted_file"

            logger.info(
                "credential_stored",
                key=key,
                storage_type=actual_storage,
                has_metadata=bool(metadata)
            )

            return {
                "storage_type": actual_storage,
                "storage_key": storage_key,
                "key_hint": self._make_hint(secret)
            }

        except Exception as e:
            # Ensure exception message doesn't contain secret
            safe_msg = self._sanitize_error(str(e), secret)
            logger.error("credential_store_failed", key=key, error=safe_msg)
            raise SecretMaskingError(f"Failed to store credential: {safe_msg}") from None

    def get(self, storage_type: str, storage_key: str) -> Optional[str]:
        """
        Retrieve a credential.

        Args:
            storage_type: "keyring" or "encrypted_file"
            storage_key: The storage key returned by store()

        Returns:
            The secret value, or None if not found

        Raises:
            SecretMaskingError: If retrieval fails
        """
        try:
            if storage_type == "keyring":
                if not self.keyring_available:
                    logger.error("keyring_not_available", key=storage_key)
                    return None
                return self._get_keyring(storage_key)
            elif storage_type == "encrypted_file":
                return self._get_file(storage_key)
            else:
                logger.error("unknown_storage_type", storage_type=storage_type)
                return None

        except Exception as e:
            logger.error("credential_get_failed", key=storage_key, error=str(e))
            raise SecretMaskingError(f"Failed to retrieve credential: {str(e)}") from None

    def rotate(
        self,
        storage_type: str,
        storage_key: str,
        new_secret: str
    ) -> Dict[str, str]:
        """
        Rotate a credential (replace with new value).

        Args:
            storage_type: Current storage type
            storage_key: Current storage key
            new_secret: New secret value

        Returns:
            Dict with updated storage info
        """
        # Get existing metadata if available
        metadata = self._get_metadata(storage_type, storage_key)

        # Store new secret
        result = self.store(storage_key, new_secret, storage_type, metadata)

        logger.info("credential_rotated", key=storage_key, storage_type=storage_type)

        return result

    def delete(self, storage_type: str, storage_key: str) -> bool:
        """
        Delete a credential.

        Args:
            storage_type: Storage type
            storage_key: Storage key

        Returns:
            True if deleted, False if not found
        """
        try:
            if storage_type == "keyring":
                return self._delete_keyring(storage_key)
            elif storage_type == "encrypted_file":
                return self._delete_file(storage_key)
            else:
                return False
        except Exception as e:
            logger.error("credential_delete_failed", key=storage_key, error=str(e))
            return False

    # Private methods

    def _store_keyring(self, key: str, secret: str, metadata: Optional[Dict] = None):
        """Store in system keyring."""
        service_name = "herdr-opencode"
        self.keyring.set_password(service_name, key, secret)

        # Store metadata separately if provided
        if metadata:
            meta_key = f"{key}_metadata"
            self.keyring.set_password(service_name, meta_key, json.dumps(metadata))

    def _get_keyring(self, key: str) -> Optional[str]:
        """Get from system keyring."""
        service_name = "herdr-opencode"
        return self.keyring.get_password(service_name, key)

    def _delete_keyring(self, key: str) -> bool:
        """Delete from system keyring."""
        service_name = "herdr-opencode"
        try:
            self.keyring.delete_password(service_name, key)
            # Also delete metadata if exists
            try:
                self.keyring.delete_password(service_name, f"{key}_metadata")
            except:
                pass
            return True
        except self.keyring.errors.PasswordDeleteError:
            return False

    def _get_or_create_key(self) -> bytes:
        """Get or create encryption key for file storage."""
        key_file = self.fallback_dir / ".key"

        if key_file.exists():
            return key_file.read_bytes()

        # Generate new key
        from cryptography.fernet import Fernet
        key = Fernet.generate_key()
        key_file.write_bytes(key)
        key_file.chmod(0o600)
        logger.info("encryption_key_created", path=str(key_file))
        return key

    def _store_file(self, key: str, secret: str, metadata: Optional[Dict] = None) -> str:
        """Store in encrypted file (fallback)."""
        from cryptography.fernet import Fernet

        safe_key = self._sanitize_filename(key)
        file_path = self.fallback_dir / f"{safe_key}.cred"

        data = {
            "secret": secret,
            "metadata": metadata or {},
            "stored_at": datetime.now(timezone.utc).isoformat()
        }

        # Encrypt with Fernet
        fernet = Fernet(self._get_or_create_key())
        encrypted = fernet.encrypt(json.dumps(data).encode())

        file_path.write_bytes(encrypted)
        file_path.chmod(0o600)

        return safe_key

    def _get_file(self, storage_key: str) -> Optional[str]:
        """Get from encrypted file."""
        from cryptography.fernet import Fernet

        file_path = self.fallback_dir / f"{storage_key}.cred"
        if not file_path.exists():
            return None

        # Decrypt with Fernet
        fernet = Fernet(self._get_or_create_key())
        encrypted = file_path.read_bytes()
        decrypted = fernet.decrypt(encrypted)

        data = json.loads(decrypted.decode())
        return data["secret"]

    def _delete_file(self, storage_key: str) -> bool:
        """Delete encrypted file."""
        file_path = self.fallback_dir / f"{storage_key}.cred"
        if file_path.exists():
            file_path.unlink()
            return True
        return False

    def _get_metadata(self, storage_type: str, storage_key: str) -> Optional[Dict]:
        """Get metadata for a credential."""
        from cryptography.fernet import Fernet

        try:
            if storage_type == "keyring" and self.keyring_available:
                service_name = "herdr-opencode"
                meta_json = self.keyring.get_password(service_name, f"{storage_key}_metadata")
                return json.loads(meta_json) if meta_json else None
            elif storage_type == "encrypted_file":
                file_path = self.fallback_dir / f"{storage_key}.cred"
                if file_path.exists():
                    fernet = Fernet(self._get_or_create_key())
                    encrypted = file_path.read_bytes()
                    decrypted = fernet.decrypt(encrypted)
                    data = json.loads(decrypted.decode())
                    return data.get("metadata")
        except:
            return None

    @staticmethod
    def _mask_value(secret: str, visible_chars: int = 4) -> str:
        """Mask a secret value for logging."""
        if len(secret) <= visible_chars * 2:
            return "***"
        return f"{secret[:visible_chars]}...{secret[-visible_chars:]}"

    @staticmethod
    def _make_hint(secret: str) -> str:
        """Create a hint from secret for identification."""
        return CredentialManager._mask_value(secret, 3)

    @staticmethod
    def _sanitize_error(error_msg: str, secret: str) -> str:
        """Remove any occurrence of secret from error message."""
        if secret in error_msg:
            return error_msg.replace(secret, "***REDACTED***")
        return error_msg

    @staticmethod
    def _sanitize_filename(key: str) -> str:
        """Make a safe filename from key."""
        return re.sub(r'[^a-zA-Z0-9_-]', '_', key)

    def check_transcript_for_secrets(self, transcript: str, known_hints: list[str]) -> bool:
        """
        Check if transcript might contain secrets.

        Args:
            transcript: Transcript text to check
            known_hints: List of key hints to look for

        Returns:
            True if safe, False if secrets detected
        """
        # Look for patterns that might be API keys
        patterns = [
            r'sk-[a-zA-Z0-9_-]{40,}',  # OpenAI style (including sk-proj-)
            r'sk-ant-api\d+-[a-zA-Z0-9_-]{32,}',  # Anthropic style
            r'Bearer [a-zA-Z0-9_-]{32,}',  # Bearer tokens
            r'\b\d{8,10}:[A-Za-z0-9_-]{35}\b',  # Telegram bot token
        ]

        for pattern in patterns:
            if re.search(pattern, transcript):
                logger.error("secret_detected_in_transcript", pattern=pattern)
                return False

        # Also check for known hints in full form
        for hint in known_hints:
            # If hint is like "sk-...xyz", check if full key might be present
            if '...' in hint:
                prefix, suffix = hint.split('...')
                if prefix and suffix:
                    # Look for prefix followed by many chars and then suffix
                    full_pattern = re.escape(prefix) + r'[a-zA-Z0-9_-]{10,}' + re.escape(suffix)
                    if re.search(full_pattern, transcript):
                        logger.error("secret_detected_via_hint", hint=hint)
                        return False

        return True

    _SECRET_PATTERNS = (
        r"sk-[a-zA-Z0-9_-]{40,}",
        r"sk-ant-api\d+-[a-zA-Z0-9_-]{32,}",
        r"Bearer [a-zA-Z0-9_-]{32,}",
        r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b",
    )

    def redact_transcript(self, data: Any, namespace: str):
        """Replace secret-like values in a transcript with vault placeholders.

        Returns ``(redacted_data, vault_ref)``.  ``vault_ref`` is ``None`` when
        nothing was detected.  The original values are stored in an encrypted
        file vault and are never written to events or logs.
        """
        import re as _re
        import uuid as _uuid

        mapping: dict[str, str] = {}
        by_value: dict[str, str] = {}
        pattern = _re.compile("|".join(self._SECRET_PATTERNS))

        def walk(value):
            if isinstance(value, dict):
                return {key: walk(item) for key, item in value.items()}
            if isinstance(value, list):
                return [walk(item) for item in value]
            if not isinstance(value, str):
                return value

            def replace(match):
                secret = match.group(0)
                if secret in by_value:
                    return by_value[secret]
                placeholder = f"[secret:{namespace}:{len(mapping)}]"
                mapping[placeholder] = secret
                by_value[secret] = placeholder
                return placeholder

            return pattern.sub(replace, value)

        redacted = walk(data)
        if not mapping:
            return redacted, None

        key = f"transfer:{namespace}:{_uuid.uuid4().hex}"
        stored = self.store(
            key,
            json.dumps(mapping),
            storage_type="encrypted_file",
            metadata={"kind": "transfer-transcript", "session_id": namespace},
        )
        return redacted, {
            "storage_type": stored["storage_type"],
            "storage_key": stored["storage_key"],
            "count": len(mapping),
        }

    def resolve_transcript(self, data: Any, vault_ref: Optional[Dict[str, Any]]):
        """Restore placeholders from the encrypted transfer vault."""
        if not vault_ref:
            return data
        raw = self.get(vault_ref["storage_type"], vault_ref["storage_key"])
        if not raw:
            raise SecretMaskingError("Transfer secret vault entry is missing")
        mapping = json.loads(raw)

        def walk(value):
            if isinstance(value, dict):
                return {key: walk(item) for key, item in value.items()}
            if isinstance(value, list):
                return [walk(item) for item in value]
            if not isinstance(value, str):
                return value
            for placeholder, secret in mapping.items():
                value = value.replace(placeholder, secret)
            return value

        return walk(data)
