# Phase 6: Accounts and Credentials - Usage Guide

## Overview

Phase 6 implements secure credential management and provider adapters for multi-provider AI model access.

**Key Principles:**
- Secrets stored in system keyring (secretstorage) or encrypted file
- No secrets in Git, database, logs, or events
- No automatic provider/account fallback on auth failure
- Balance/usage marked with source and confidence
- Explicit error messages for auth failures

## Components

### CredentialManager

Stores and retrieves API keys securely.

**Storage backends:**
1. **System keyring** (preferred) - uses secretstorage on Linux
2. **Encrypted file** (fallback) - Fernet encryption in `~/.opencode/credentials.enc`

**API:**

```python
from credentials.manager import CredentialManager

# Create manager
cm = CredentialManager()

# Store credential
result = cm.store("provider:account", "sk-api-key-12345")
# Returns: {
#     "storage_type": "keyring",
#     "storage_key": "provider:account",
#     "key_hint": "sk-...345"
# }

# Retrieve credential
storage_type = result["storage_type"]
storage_key = result["storage_key"]
api_key = cm.get(storage_type, storage_key)

# Rotate credential
cm.rotate(storage_type, storage_key, new_secret="sk-new-key")

# Delete credential
cm.delete(storage_type, storage_key)
```

**Secret Masking:**

All secrets are automatically masked in logs and error messages:
- `sk-ant-api03-secret-key-here` → `sk-...ere` (key_hint)
- Prevents leaks in audit logs, Telegram messages, transcript exports

### Provider Adapters

Abstract interface for different AI providers.

**Base Interface:**

```python
class ProviderAdapter:
    def validate_credential(self, credential: str) -> Tuple[bool, Optional[str]]:
        """Validate API key. Returns (is_valid, error_message)."""
        
    def get_balance(self) -> Dict[str, Any]:
        """Get account balance. Returns {"status": "ok|unknown", "balance": ...}"""
        
    def list_models(self) -> List[str]:
        """List available models for this provider."""
```

#### Anthropic Adapter

```python
from providers.anthropic import AnthropicAdapter

adapter = AnthropicAdapter()

# Validate API key
is_valid, error = adapter.validate_credential("sk-ant-...")
if not is_valid:
    print(f"Auth failed: {error}")

# Get balance (always returns "unknown" for Anthropic)
balance = adapter.get_balance()
# {"status": "unknown", "message": "Anthropic does not expose balance via API"}

# List models
models = adapter.list_models()
# ["claude-opus-5-5", "claude-sonnet-5-5", ...]
```

#### OpenAI Adapter

```python
from providers.openai.adapter import OpenAIAdapter

adapter = OpenAIAdapter()

# Similar API to Anthropic
is_valid, error = adapter.validate_credential("sk-...")
balance = adapter.get_balance()
models = adapter.list_models()
```

### AccountManager

High-level service for managing accounts in orchestrator database.

```python
from app.services.account_manager import AccountManager
from sqlalchemy.orm import Session

# In FastAPI endpoint
account_mgr = AccountManager(db: Session)

# Add account
account_id = await account_mgr.add_account(
    provider_id=provider_id,
    backend_id=backend_id,
    account_name="main",
    api_key="sk-...",
    metadata={"team": "research"}
)

# Get balance
balance_info = await account_mgr.get_balance(account_id)
# {
#     "balance": 10.50,
#     "currency": "USD",
#     "status": "ok",
#     "source": "official_api",
#     "fetched_at": "2026-10-23T14:30:00Z"
# }

# Rotate key
await account_mgr.rotate_credential(account_id, new_api_key="sk-new-...")

# Delete account (removes from DB and keyring)
await account_mgr.delete_account(account_id)
```

## REST API Endpoints

### Providers

**List providers:**
```bash
GET /api/v1/providers

# Response:
[
  {
    "provider_id": "anthropic",
    "display_name": "Anthropic",
    "supported_features": ["chat", "streaming"],
    "backends": [
      {"backend_id": "anthropic-api", "type": "api"},
      {"backend_id": "anthropic-cli", "type": "subscription_cli"}
    ]
  }
]
```

**Create provider:**
```bash
POST /api/v1/providers
{
  "provider_id": "anthropic",
  "display_name": "Anthropic",
  "adapter_module": "providers.anthropic",
  "supported_features": ["chat", "streaming"]
}
```

**Get provider details:**
```bash
GET /api/v1/providers/{provider_id}

# Response includes backends, models, capabilities
```

### Backends

**Create backend:**
```bash
POST /api/v1/providers/backends
{
  "backend_id": "anthropic-api",
  "provider_id": "anthropic",
  "type": "api",
  "adapter_name": "anthropic_api",
  "config": {
    "base_url": "https://api.anthropic.com",
    "timeout": 60
  }
}
```

### Accounts

**Add account:**
```bash
POST /api/v1/accounts
{
  "provider_id": "anthropic",
  "backend_id": "anthropic-api",
  "account_name": "main",
  "api_key": "sk-ant-...",
  "metadata": {
    "team": "research",
    "cost_center": "AI-001"
  }
}

# Response:
{
  "account_id": "acc_123",
  "provider_id": "anthropic",
  "account_name": "main",
  "auth_status": "valid",
  "balance_status": "unknown"
}
```

**List accounts:**
```bash
GET /api/v1/accounts?provider_id=anthropic

# Response:
[
  {
    "account_id": "acc_123",
    "provider_id": "anthropic",
    "backend_id": "anthropic-api",
    "account_name": "main",
    "auth_status": "valid",
    "balance_status": "unknown",
    "created_at": "2026-10-23T10:00:00Z"
  }
]
```

**Get balance:**
```bash
GET /api/v1/accounts/{account_id}/balance

# Response:
{
  "balance": 10.50,
  "currency": "USD",
  "status": "ok",
  "source": "official_api",
  "fetched_at": "2026-10-23T14:30:00Z",
  "confidence": "high"
}

# Or for providers without balance API:
{
  "status": "unknown",
  "message": "Anthropic does not expose balance via API"
}
```

**Rotate API key:**
```bash
POST /api/v1/accounts/{account_id}/rotate-key
{
  "new_api_key": "sk-ant-new-key"
}

# Response:
{
  "account_id": "acc_123",
  "auth_status": "valid",
  "rotated_at": "2026-10-23T14:35:00Z"
}
```

**Delete account:**
```bash
DELETE /api/v1/accounts/{account_id}

# Removes from database AND keyring
# Response: 204 No Content
```

## Security Features

### No Secrets in Database

The `accounts` table stores only a reference:

```sql
accounts (
  account_id,
  provider_id,
  backend_id,
  credential_ref,  -- e.g. "keyring:anthropic:main"
  ...
)
```

The actual API key is in keyring or encrypted file, never in `accounts.credential_ref`.

### No Secrets in Logs

CredentialManager automatically masks secrets:

```python
# Before logging/displaying error:
error_msg = "API call failed with key sk-ant-secret"

# After masking:
logger.error(error_msg)  # Logs: "API call failed with key sk-...ret"
```

### No Automatic Fallback

When auth fails, session **stops** with explicit error:

```
Account 'anthropic:main' authentication failed: Invalid API key
Session paused. Fix credential and resume.
```

No silent switch to another account/provider.

### Transcript Export Safety

Before exporting session transcript for transfer:

1. AccountManager scans content for secrets
2. Masks any detected API keys
3. Warns if potential secrets found

## Database Schema

```sql
-- Provider definition
providers (
  provider_id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  adapter_module TEXT NOT NULL,
  supported_features JSONB,
  created_at TIMESTAMP
);

-- Backend configuration (api vs subscription_cli)
backends (
  backend_id TEXT PRIMARY KEY,
  provider_id TEXT REFERENCES providers,
  type TEXT CHECK (type IN ('api', 'subscription_cli')),
  adapter_name TEXT NOT NULL,
  config JSONB,
  created_at TIMESTAMP
);

-- Account with credential reference (no secrets!)
accounts (
  account_id TEXT PRIMARY KEY,
  provider_id TEXT REFERENCES providers,
  backend_id TEXT REFERENCES backends,
  account_name TEXT NOT NULL,
  credential_ref TEXT NOT NULL,  -- "keyring:provider:account"
  auth_status TEXT DEFAULT 'unknown',
  balance_status TEXT DEFAULT 'unknown',
  metadata JSONB,
  created_at TIMESTAMP,
  updated_at TIMESTAMP
);
```

## Adding a New Provider

1. **Create adapter module:**

```python
# src/providers/newprovider.py

from .base import ProviderAdapter

class NewProviderAdapter(ProviderAdapter):
    KNOWN_MODELS = ["model-1", "model-2"]
    
    def validate_credential(self, credential: str) -> Tuple[bool, Optional[str]]:
        # Make minimal API call to validate
        try:
            response = httpx.post(
                "https://api.newprovider.com/v1/validate",
                headers={"Authorization": f"Bearer {credential}"},
                timeout=10.0
            )
            return response.status_code == 200, None
        except Exception as e:
            return False, str(e)
    
    def get_balance(self) -> Dict[str, Any]:
        # If provider has balance API:
        return {"status": "ok", "balance": 10.50, "currency": "USD"}
        
        # If not:
        return {"status": "unknown", "message": "Provider does not expose balance"}
    
    def list_models(self) -> List[str]:
        return self.KNOWN_MODELS
```

2. **Register provider:**

```bash
POST /api/v1/providers
{
  "provider_id": "newprovider",
  "display_name": "New Provider",
  "adapter_module": "providers.newprovider",
  "supported_features": ["chat", "streaming"]
}
```

3. **Create backend:**

```bash
POST /api/v1/providers/backends
{
  "backend_id": "newprovider-api",
  "provider_id": "newprovider",
  "type": "api",
  "adapter_name": "newprovider_api"
}
```

4. **Add account:**

```bash
POST /api/v1/accounts
{
  "provider_id": "newprovider",
  "backend_id": "newprovider-api",
  "account_name": "main",
  "api_key": "np-key-12345"
}
```

## Testing

### Unit Tests

```bash
cd src/orchestrator
source venv/bin/activate
pytest tests/unit/credentials/ -v
pytest tests/unit/providers/ -v
```

### Integration Tests

```bash
# Set API keys in environment
export ANTHROPIC_API_KEY="sk-ant-..."
export OPENAI_API_KEY="sk-..."

# Run integration tests
pytest tests/integration/test_accounts_flow.py -v
```

Tests cover:
- Credential storage/retrieval/deletion cycle
- Secret masking in key_hint
- Provider auth validation
- Balance queries
- Model listing
- No automatic fallback on auth failure

### Security Tests

Check that secrets don't leak:

```bash
# 1. Add account via API
# 2. Check database - should see credential_ref, not API key
# 3. Check logs - secrets should be masked
# 4. Export transcript - secrets should be masked
# 5. Query balance - errors should mask secrets
```

## Troubleshooting

### Auth Failures

**Symptom:** `auth_status: "invalid"`

**Diagnosis:**
1. Check API key format
2. Verify key is active on provider dashboard
3. Check network connectivity
4. Review adapter logs for specific error

**Fix:**
```bash
POST /api/v1/accounts/{account_id}/rotate-key
{
  "new_api_key": "sk-new-valid-key"
}
```

### Keyring Access Issues

**Symptom:** `Failed to store in keyring, falling back to encrypted file`

**Linux:** Install `secretstorage` and ensure dbus/keyring daemon running:
```bash
pip install secretstorage
systemctl --user status dbus
```

**Alternative:** Use encrypted file fallback (automatic)

### Balance Unknown

**Symptom:** `balance_status: "unknown"`

**Causes:**
- Provider doesn't expose balance API (e.g. Anthropic)
- API key lacks balance read permission
- Network error

**Check:**
```bash
GET /api/v1/accounts/{account_id}/balance

# Response shows reason:
{
  "status": "unknown",
  "message": "Anthropic does not expose balance via API",
  "source": "adapter"
}
```

### Migration Between Storage Backends

Move credentials from encrypted file to keyring:

```python
# Read from old storage
old_cm = CredentialManager(fallback_dir="~/.opencode")
api_key = old_cm.get("encrypted_file", "provider:account")

# Store in new storage
new_cm = CredentialManager()
result = new_cm.store("provider:account", api_key)

# Verify
assert new_cm.get(result["storage_type"], result["storage_key"]) == api_key

# Delete from old storage
old_cm.delete("encrypted_file", "provider:account")
```

## Next Phase

**Phase 7: Model Router and Policy Engine**

Will use accounts from Phase 6 to:
- Select model based on task requirements
- Enforce budget limits per account
- Route requests to appropriate backend (api vs subscription_cli)
- Apply usage quotas and rate limits
