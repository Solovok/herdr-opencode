"""OpenAI provider adapter."""

from typing import Tuple, Optional, List, Dict, Any
from datetime import datetime, timezone
import httpx
import structlog

from ..base import ProviderAdapter

logger = structlog.get_logger(__name__)


class OpenAIAdapter(ProviderAdapter):
    """Adapter for OpenAI API."""

    API_BASE = "https://api.openai.com/v1"

    def validate_credential(self, credential: str) -> Tuple[bool, Optional[str]]:
        """
        Validate OpenAI API key by listing models.

        Uses /v1/models endpoint which requires authentication.
        """
        if not credential or not credential.startswith("sk-"):
            return False, "Invalid OpenAI API key format (should start with sk-)"

        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.get(
                    f"{self.API_BASE}/models",
                    headers={
                        "Authorization": f"Bearer {credential}",
                        "Content-Type": "application/json"
                    }
                )

                if response.status_code == 200:
                    return True, None
                elif response.status_code == 401:
                    error_data = response.json() if response.content else {}
                    error_msg = error_data.get("error", {}).get("message", "Invalid API key")
                    return False, error_msg
                elif response.status_code == 429:
                    # Rate limited but key is valid
                    return True, None
                else:
                    error_data = response.json() if response.content else {}
                    error_msg = error_data.get("error", {}).get("message", f"HTTP {response.status_code}")
                    return False, f"Validation failed: {error_msg}"

        except httpx.TimeoutException:
            return False, "Request timeout"
        except Exception as e:
            logger.error("credential_validation_error", error=str(e))
            return False, f"Validation error: {str(e)}"

    def get_balance(self, credential: str) -> Optional[Dict[str, Any]]:
        """
        Query OpenAI account balance.

        Note: OpenAI removed public balance API in 2023. Returns "unknown".
        Usage can be tracked via /v1/usage endpoint with proper permissions.
        """
        return {
            "balance": "unknown",
            "currency": "USD",
            "usage": {},
            "quotas": {},
            "source": "openai_api",
            "timestamp": datetime.now(timezone.utc)
        }

    def list_models(self, credential: str) -> List[str]:
        """
        List available OpenAI models.

        Queries /v1/models endpoint and returns model IDs.
        """
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.get(
                    f"{self.API_BASE}/models",
                    headers={
                        "Authorization": f"Bearer {credential}",
                        "Content-Type": "application/json"
                    }
                )

                if response.status_code == 200:
                    data = response.json()
                    models = [m["id"] for m in data.get("data", [])]
                    # Filter to main models (exclude fine-tuned variants)
                    main_models = [
                        m for m in models
                        if not m.startswith("ft:") and not m.startswith("ft-")
                    ]
                    return sorted(main_models)
                else:
                    logger.error("list_models_failed", status=response.status_code)
                    return []

        except Exception as e:
            logger.error("list_models_error", error=str(e))
            return []
