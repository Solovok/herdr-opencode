# Phase 6: Providers, Accounts, and Credentials

## Overview

Phase 6 separates provider configuration from credentials and implements secure secret management.

**Key concepts:**
- **Provider**: Service (Anthropic, OpenAI, etc.)
- **Account**: Billing scope within a provider
- **Credential**: Secret (API key) stored securely
- **Backend**: Access method (`api` or `subscription_cli`)

## Architecture

```
┌─────────────┐     ┌──────────────────┐     ┌──────────────┐
│  Provider   │────→│     Account      │────→│  Credential  │
│             │     │                  │     │   (keyring)  │
│ - anthropic │     │ - name           │     │              │
│ - openai    │     │ - auth_status    │     │ - API key    │
│ - ...       │     │ - balance_status │     │ - secure     │
└─────────────┘     └──────────────────┘     └──────────────┘
       │                     │
       │                     │
       ▼                     ▼
┌─────────────┐     ┌──────────────────┐
│   Backend   │     │  Provider        │
│             │     │  Adapter         │
│ - api       │     │                  │
│ - sub_cli   │     │ - validate_auth()│
└─────────────┘     │ - get_balance()  │
                    │ - list_models()  │
                    └──────────────────┘
```

## Security Guarantees

✅ **Secrets NEVER in:**
- Git
- Database (only `credential_ref`)
- Logs
- Events
- Telegram
- Transcripts

✅ **Secret storage:**
- Primary: System keyring (`secretstorage` on Linux)
- Fallback: Fernet-encrypted file `~/.opencode/credentials.enc`
- Permissions: 0600

✅ **Automatic masking:**
- Errors: `sk-ant-api03***`
- Logs: secret values redacted
- Transcript: checked before export

## Usage Examples

### 1. Add Anthropic Account

```bash
# API endpoint
curl -X POST http://localhost:8000/api/v1/accounts \
  -H "Content-Type: application/json" \
  -d '{
    "provider_name": "anthropic",
    "account_name": "main-anthropic",
    "api_key": "sk-ant-api03-...",
    "backend_type": "api"
  }'
```

**Response:**
```json
{
  "id": "acc_123",
  "provider_name": "anthropic",
  "account_name": "main-anthropic",
  "auth_status": "valid",
  "balance_status": "unknown",
  "credential_ref": "herdr:acc_123:anthropic:main",
  "backend_type": "api",
  "created_at": "2026-10-23T14:00:00Z"
}
```

### 2. Add OpenAI Account

```bash
curl -X POST http://localhost:8000/api/v1/accounts \
  -H "Content-Type: application/json" \
  -d '{
    "provider_name": "openai",
    "account_name": "backup-openai",
    "api_key": "sk-proj-...",
    "backend_type": "api"
  }'
```

### 3. List Accounts

```bash
curl http://localhost:8000/api/v1/accounts
```

**Response:**
```json
{
  "accounts": [
    {
      "id": "acc_123",
      "provider_name": "anthropic",
      "account_name": "main-anthropic",
      "auth_status": "valid",
      "balance_status": "unknown",
      "backend_type": "api"
    },
    {
      "id": "acc_124",
      "provider_name": "openai",
      "account_name": "backup-openai",
      "auth_status": "valid",
      "balance_status": "active",
      "backend_type": "api"
    }
  ]
}
```

### 4. Check Balance

```bash
curl http://localhost:8000/api/v1/accounts/acc_123/balance
```

**Response (Anthropic):**
```json
{
  "account_id": "acc_123",
  "balance": {
    "status": "unknown",
    "reason": "Anthropic API does not provide balance endpoint"
  },
  "checked_at": "2026-10-23T14:05:00Z"
}
```

**Response (OpenAI with billing API access):**
```json
{
  "account_id": "acc_124",
  "balance": {
    "status": "active",
    "amount": 42.50,
    "currency": "USD",
    "source": "official_api"
  },
  "checked_at": "2026-10-23T14:05:00Z"
}
```

### 5. Rotate API Key

```bash
curl -X POST http://localhost:8000/api/v1/accounts/acc_123/rotate-key \
  -H "Content-Type: application/json" \
  -d '{
    "new_api_key": "sk-ant-api03-new-key-here..."
  }'
```

### 6. Delete Account

```bash
curl -X DELETE http://localhost:8000/api/v1/accounts/acc_123
```

**Effect:**
- Account removed from DB
- Credential deleted from keyring
- Associated sessions marked as `credential_revoked`

## Python SDK Usage

### Initialize

```python
from credentials.manager import CredentialManager
from app.services.account_manager import AccountManager

# Initialize managers
cred_mgr = CredentialManager()
account_mgr = AccountManager(cred_mgr)
```

### Add Account Programmatically

```python
# Add Anthropic account
account = account_mgr.add_account(
    provider_name="anthropic",
    account_name="main-anthropic",
    api_key="sk-ant-api03-...",
    backend_type="api"
)

print(f"Account ID: {account.id}")
print(f"Auth status: {account.auth_status}")
```

### Get Balance

```python
balance_info = account_mgr.get_balance(account.id)

if balance_info["status"] == "active":
    print(f"Balance: {balance_info['amount']} {balance_info['currency']}")
elif balance_info["status"] == "unknown":
    print(f"Balance unknown: {balance_info['reason']}")
```

### Rotate Key

```python
account_mgr.rotate_key(
    account_id="acc_123",
    new_api_key="sk-ant-api03-new..."
)
```

### List Accounts with Filter

```python
accounts = account_mgr.list_accounts(
    provider_name="anthropic",
    auth_status="valid"
)

for acc in accounts:
    print(f"{acc.account_name}: {acc.auth_status}")
```

## Provider Adapters

### Anthropic Adapter

```python
from providers.anthropic import AnthropicAdapter

adapter = AnthropicAdapter(api_key="sk-ant-...")

# Validate auth
if adapter.validate_auth():
    print("✅ Auth valid")
else:
    print("❌ Auth failed")

# List models
models = adapter.list_models()
# Returns: ["claude-opus-5-5", "claude-sonnet-5-5", ...]

# Get balance (always unknown for Anthropic)
balance = adapter.get_balance()
# Returns: {"status": "unknown", "reason": "..."}
```

### OpenAI Adapter

```python
from providers.openai.adapter import OpenAIAdapter

adapter = OpenAIAdapter(api_key="sk-proj-...")

# Validate auth
if adapter.validate_auth():
    print("✅ Auth valid")

# List models
models = adapter.list_models()
# Returns: ["gpt-4", "gpt-4-turbo", "gpt-3.5-turbo", ...]

# Get balance (if billing API enabled)
balance = adapter.get_balance()
# Returns: {"status": "active", "amount": 50.0, "currency": "USD", ...}
```

## Error Handling

### Auth Failure - NO Automatic Fallback

```python
try:
    account = account_mgr.add_account(
        provider_name="anthropic",
        account_name="test",
        api_key="invalid-key",
        backend_type="api"
    )
except Exception as e:
    # ❌ WRONG: Automatically try another account
    # ✅ RIGHT: Return error, require explicit choice
    print(f"Auth failed: {e}")
    # User must provide valid key or choose different account
```

### Secret Masking in Errors

```python
from credentials.manager import CredentialManager

cred_mgr = CredentialManager()
secret = "sk-ant-api03-secret-key"

error_msg = f"API call failed with key {secret}"
masked = cred_mgr.mask_secret(error_msg, secret)

# Output: "API call failed with key sk-a***"
```

### Transcript Secret Check

```python
# Before exporting transcript
leaked = cred_mgr.check_transcript_for_secrets(transcript_text)

if leaked:
    raise SecurityError(f"Secrets leaked: {leaked}")
```

## Database Schema

### Providers Table

```sql
CREATE TABLE providers (
    id VARCHAR PRIMARY KEY,
    name VARCHAR UNIQUE NOT NULL,
    display_name VARCHAR,
    capabilities JSONB,
    created_at TIMESTAMP DEFAULT NOW()
);
```

### Accounts Table

```sql
CREATE TABLE accounts (
    id VARCHAR PRIMARY KEY,
    provider_id VARCHAR REFERENCES providers(id),
    account_name VARCHAR NOT NULL,
    credential_ref VARCHAR NOT NULL,  -- Reference to keyring, NOT the secret
    auth_status VARCHAR DEFAULT 'unknown',
    balance_status VARCHAR DEFAULT 'unknown',
    backend_type VARCHAR NOT NULL,  -- 'api' or 'subscription_cli'
    local_limits JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

### Credential Refs Table

```sql
CREATE TABLE credentials_refs (
    credential_ref VARCHAR PRIMARY KEY,
    account_id VARCHAR REFERENCES accounts(id),
    storage_backend VARCHAR DEFAULT 'keyring',  -- or 'file'
    created_at TIMESTAMP,
    last_rotated_at TIMESTAMP
);
```

## Configuration

### Keyring Setup (Linux)

```bash
# Install secretstorage
pip install secretstorage

# Verify keyring works
python -c "import keyring; print(keyring.get_keyring())"
```

### File Fallback

If keyring unavailable, credentials stored in:
```
~/.opencode/credentials.enc
```

Encrypted with Fernet (symmetric encryption), permissions 0600.

## Testing

### Unit Tests

```bash
cd src/orchestrator
pytest tests/unit/test_credential_manager.py -v
pytest tests/unit/test_anthropic_adapter.py -v
pytest tests/unit/test_openai_adapter.py -v
```

### Integration Tests

```bash
# Requires real API keys
export ANTHROPIC_API_KEY="sk-ant-..."
export OPENAI_API_KEY="sk-proj-..."

pytest tests/integration/test_accounts_flow.py -v
```

### Manual Testing

```bash
# Start orchestrator
./scripts/start-orchestrator.sh

# Add account (different terminal)
curl -X POST http://localhost:8000/api/v1/accounts \
  -H "Content-Type: application/json" \
  -d @test-account.json

# Check balance
curl http://localhost:8000/api/v1/accounts/acc_123/balance
```

## Troubleshooting

### "Keyring backend not found"

```bash
# Install secretstorage for Linux
pip install secretstorage

# Or rely on file fallback
# Credentials will be stored in ~/.opencode/credentials.enc
```

### "Auth failed" on valid key

1. Check key format:
   - Anthropic: `sk-ant-api03-...`
   - OpenAI: `sk-proj-...` or `sk-...`

2. Verify API access:
```bash
# Test Anthropic
curl https://api.anthropic.com/v1/messages \
  -H "x-api-key: $ANTHROPIC_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "content-type: application/json" \
  -d '{"model":"claude-sonnet-5-5","max_tokens":10,"messages":[{"role":"user","content":"Hi"}]}'

# Test OpenAI
curl https://api.openai.com/v1/models \
  -H "Authorization: Bearer $OPENAI_API_KEY"
```

### "Balance unknown"

**Anthropic:** Normal. Anthropic API does not expose balance endpoint.

**OpenAI:** Check if billing API access enabled in OpenAI dashboard.

### Secrets in logs

Check `CredentialManager.mask_secret()` is called on all error messages.

## Migration from Phase 5

Phase 5 sessions used hardcoded provider. To migrate:

1. Add accounts for existing providers:
```bash
curl -X POST http://localhost:8000/api/v1/accounts \
  -d '{"provider_name":"anthropic", "account_name":"migrated", "api_key":"...", "backend_type":"api"}'
```

2. Update sessions to reference account:
```sql
UPDATE logical_sessions
SET account_id = 'acc_123'
WHERE provider_id = 'anthropic' AND account_id IS NULL;
```

3. Remove hardcoded credentials from old config.

## Next Steps (Phase 7)

Phase 7 will add:
- Model router (recommend model based on task)
- Policy engine (enforce allowed models/tools)
- Budget integration (check before session start)

Phase 6 provides the foundation: accounts are validated, balances known (when available), and credentials secured.
