"""Anthropic provider adapter."""

import httpx
import structlog
from typing import Dict, Any, List, Optional, Tuple

from .base import ProviderAdapter

logger = structlog.get_logger(__name__)


class AnthropicAdapter(ProviderAdapter):
    """Adapter for Anthropic (Claude API)."""

    KNOWN_MODELS = [
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-fable-5-1",
        "claude-3-5-sonnet-20241022",
        "claude-3-5-haiku-20241022",
        "claude-3-opus-20240229",
        "claude-3-sonnet-20240229",
        "claude-3-haiku-20240307",
    ]

    def validate_credential(self, credential: str) -> Tuple[bool, Optional[str]]:
        """
        Validate Anthropic API key.

        Args:
            credential: API key (sk-ant-...)

        Returns:
            (is_valid, error_message)
        """
        if not credential or not credential.startswith("sk-ant-"):
            return False, "Invalid API key format (expected sk-ant-...)"

        # Try a minimal API call to validate the key
        try:
            with httpx.Client(timeout=10.0) as client:
                # Try to call messages endpoint with minimal payload
                # This will fail with 400 but auth will be checked
                response = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": credential,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": "claude-3-haiku-20240307",
                        "max_tokens": 1,
                        "messages": [{"role": "user", "content": "hi"}]
                    }
                )

                # 200 means valid (shouldn't happen with minimal request)
                # 400 with valid JSON means auth passed but request invalid (OK)
                if response.status_code in (200, 400):
                    return True, None
                elif response.status_code == 401:
                    return False, "Unauthorized (invalid API key)"
                elif response.status_code == 429:
                    return False, "Rate limited"
                else:
                    return False, f"HTTP {response.status_code}"

        except httpx.TimeoutException:
            return False, "Request timeout"
        except Exception as e:
            logger.error("credential_validation_error", error=str(e))
            return False, f"Request failed: {type(e).__name__}"

    def get_balance(self, credential: str) -> Optional[Dict[str, Any]]:
        """
        Get account balance.

        Anthropic API doesn't provide balance endpoint in public API.

        Returns:
            Balance info with source='unavailable'
        """
        return {
            "amount": "unknown",
            "currency": "USD",
            "source": "unavailable",
            "note": "Anthropic API does not expose balance in public API",
        }

    def list_models(self, credential: str) -> List[str]:
        """
        List available models.

        Anthropic doesn't have a public models list endpoint.
        Returns known models.

        Returns:
            List of model IDs
        """
        return self.KNOWN_MODELS
