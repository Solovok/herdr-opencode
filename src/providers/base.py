"""Base provider adapter interface."""

from abc import ABC, abstractmethod
from typing import Tuple, Optional, List, Dict, Any
from datetime import datetime


class ProviderAdapter(ABC):
    """
    Abstract base for provider-specific adapters.

    Each provider (Anthropic, OpenAI, etc.) implements this interface
    to provide credential validation, balance queries, and model listing.
    """

    @abstractmethod
    def validate_credential(self, credential: str) -> Tuple[bool, Optional[str]]:
        """
        Validate a credential with the provider.

        Args:
            credential: API key or token

        Returns:
            Tuple of (is_valid, error_message)
        """
        pass

    @abstractmethod
    def get_balance(self, credential: str) -> Optional[Dict[str, Any]]:
        """
        Query account balance/usage.

        Args:
            credential: Valid API key

        Returns:
            Dict with keys: balance, currency, usage, quotas, source, timestamp
            Unknown values should be the string "unknown", not None or 0.
        """
        pass

    @abstractmethod
    def list_models(self, credential: str) -> List[str]:
        """
        List available models for this account.

        Args:
            credential: Valid API key

        Returns:
            List of model identifiers
        """
        pass
