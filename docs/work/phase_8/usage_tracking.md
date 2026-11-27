# Usage Tracking & Budget Management

Comprehensive tracking of API usage, costs, and quota management for Herdr orchestrator.

## Features

- **Usage Recording**: Track tokens, requests, and costs per account/model/session
- **Budget Management**: Create and monitor budgets with soft/hard thresholds
- **Quota Tracking**: Monitor free-tier quotas with automatic resets
- **Aggregation**: Usage summaries by provider, model, account, project
- **Alerts**: Budget threshold notifications (soft/hard limits)

## Architecture

### Models

**UsageRecord** - Individual API call usage record
- Tokens (input, output, cached, reasoning)
- Cost (amount, currency)
- Metadata (model, session, account, project)
- Source (official_api, estimate, balance_check)
- Confidence (reported, estimated, inferred)

**Budget** - Spending/usage limit
- Type: global, project, session, account
- Resource: cost, tokens, requests
- Period: day, week, month, lifetime
- Thresholds: soft (warning), hard (block)

**QuotaReset** - Quota reset history
- Account ID
- Usage before reset
- Reset timestamp

### Services

**UsageService** (`app/services/usage_service.py`)
- `record_usage()` - Record API usage
- `get_usage_records()` - Query usage records
- `get_usage_summary()` - Aggregated statistics
- `create_budget()` / `update_budget()` - Budget management
- `get_budget_status()` - Current budget state
- `get_quota_status()` - Account quota state
- `reset_quota()` - Manual quota reset

### Background Jobs

**QuotaResetJob** - Automatic quota resets
- Runs hourly via APScheduler
- Checks accounts with `quota_reset_at <= now`
- Resets quota and logs usage

## API Endpoints

### Usage Records

```bash
POST /api/v1/usage/records
GET /api/v1/usage/records
GET /api/v1/usage/summary
```

### Budgets

```bash
POST /api/v1/usage/budgets
GET /api/v1/usage/budgets
GET /api/v1/usage/budgets/{budget_id}
PUT /api/v1/usage/budgets/{budget_id}
DELETE /api/v1/usage/budgets/{budget_id}
GET /api/v1/usage/budgets/{budget_id}/status
```

### Quotas

```bash
GET /api/v1/usage/quotas/{account_id}
POST /api/v1/usage/quotas/{account_id}/reset
```

## CLI Usage

### View Usage Records

```bash
# Recent usage
./cli.py usage records --days 7

# Filter by account
./cli.py usage records --account-id acc_abc123

# Filter by project
./cli.py usage records --project-id proj_xyz789
```

### Usage Summary

```bash
# Overall summary
./cli.py usage summary --days 30

# By account
./cli.py usage summary --account-id acc_abc123

# By project
./cli.py usage summary --project-id proj_xyz789
```

### Budget Management

```bash
# List budgets
./cli.py usage budgets
./cli.py usage budgets --type global
./cli.py usage budgets --all  # Include inactive

# Budget details
./cli.py usage budget-info budget_abc123

# Create budget
./cli.py usage create-budget \
  --name "Monthly Cost Limit" \
  --type global \
  --resource cost \
  --period month \
  --limit 100.00 \
  --currency USD \
  --soft-threshold 80 \
  --hard-threshold 100
```

### Quota Management

```bash
# Check quota status
./cli.py usage quota acc_abc123

# Manual quota reset
./cli.py usage reset-quota acc_abc123
```

## Usage Examples

### Recording Usage

```python
from app.services.usage_service import UsageService
from app.schemas.usage import UsageRecordCreate
from decimal import Decimal
from datetime import datetime

service = UsageService(db)

usage = UsageRecordCreate(
    account_id="acc_anthropic_001",
    session_id="session_xyz",
    model_id="claude-opus-4",
    tokens_input=1000,
    tokens_output=500,
    tokens_cached=200,
    cost_amount=Decimal("0.015"),
    currency="USD",
    source="official_api",
    confidence_status="reported",
    observed_at=datetime.utcnow()
)

record = service.record_usage(usage)
```

### Creating a Budget

```python
from app.schemas.usage import BudgetCreate
from decimal import Decimal

budget = BudgetCreate(
    name="Project Alpha Monthly Budget",
    budget_type="project",
    resource_type="cost",
    period="month",
    limit_amount=Decimal("500.00"),
    currency="USD",
    soft_threshold_percent=80,
    hard_threshold_percent=100,
    project_id="proj_alpha"
)

db_budget = service.create_budget(budget)
```

### Checking Budget Status

```python
status = service.get_budget_status("budget_abc123")

print(f"Spent: {status.spent_amount} / {status.budget.limit_amount}")
print(f"Usage: {status.percent_used}%")

if status.is_hard_threshold_exceeded:
    print("⚠ Hard limit exceeded!")
elif status.is_soft_threshold_exceeded:
    print("⚠ Soft limit exceeded")
```

### Managing Quotas

```python
# Check quota status
quota = service.get_quota_status("acc_free_001")

print(f"Type: {quota.quota_type}")
print(f"Used: {quota.quota_used:,} / {quota.quota_limit:,}")
print(f"Remaining: {quota.quota_remaining:,}")
print(f"Resets at: {quota.quota_reset_at}")

# Manual reset
if quota.percent_used >= 100:
    reset = service.reset_quota("acc_free_001")
    print(f"Quota reset at {reset.reset_at}")
```

## Account Quota Configuration

When creating an account with quota limits:

```python
from app.models.providers import Account, PricingType, QuotaType, QuotaPeriod

account = Account(
    provider_id="prov_anthropic",
    backend_id="backend_api",
    label="Free Tier Account",
    pricing_type=PricingType.FREE,
    quota_type=QuotaType.TOKENS,
    quota_tokens_limit=10000,
    quota_period=QuotaPeriod.DAILY,
    quota_reset_at=datetime.utcnow() + timedelta(days=1)
)
```

## Budget Types

### Global Budget
Applies to all usage across the orchestrator:
```python
BudgetCreate(
    budget_type="global",
    resource_type="cost",
    period="month",
    limit_amount=Decimal("1000.00")
)
```

### Project Budget
Limits usage for a specific project:
```python
BudgetCreate(
    budget_type="project",
    project_id="proj_alpha",
    resource_type="tokens",
    period="week",
    limit_amount=Decimal("1000000")  # 1M tokens
)
```

### Account Budget
Limits usage for a specific provider account:
```python
BudgetCreate(
    budget_type="account",
    account_id="acc_anthropic_001",
    resource_type="cost",
    period="day",
    limit_amount=Decimal("50.00")
)
```

### Session Budget
Limits usage for a coding session:
```python
BudgetCreate(
    budget_type="session",
    session_id="session_xyz",
    resource_type="requests",
    period="lifetime",
    limit_amount=Decimal("100")  # 100 requests max
)
```

## Resource Types

- **cost**: Track spending in currency
- **tokens**: Track token usage (input + output + cached + reasoning)
- **requests**: Track number of API calls

## Budget Periods

- **day**: Daily budget (resets at midnight UTC)
- **week**: Weekly budget (resets Monday UTC)
- **month**: Monthly budget (resets 1st of month UTC)
- **lifetime**: One-time budget (never resets)

## Quota Types

- **tokens**: Token-based quota (common for free tiers)
- **requests**: Request-based quota (rate limiting)
- **none**: No quota limits (paid accounts)

## Quota Periods

- **hourly**: Resets every hour
- **daily**: Resets at midnight UTC
- **weekly**: Resets Monday UTC
- **monthly**: Resets 1st of month UTC
- **lifetime**: Never resets automatically

## Background Job Schedule

The quota reset job runs:
- **Frequency**: Every hour
- **Function**: Check accounts with `quota_reset_at <= now`
- **Action**: Reset quota and create QuotaReset record
- **Logging**: Usage before reset is logged for analytics

## Database Schema

### usage_records
```sql
- id (PK, prefixed string)
- account_id, provider_id, backend_id, project_id, session_id
- model_id, request_id
- tokens_input, tokens_output, tokens_cached, tokens_reasoning
- requests_count
- cost_amount, currency
- source (official_api, estimate, balance_check)
- confidence_status (reported, estimated, inferred)
- observed_at (timestamp)
- metadata (JSON)
```

### budgets
```sql
- id (PK, prefixed string)
- name, description
- budget_type (global/project/session/account)
- resource_type (cost/tokens/requests)
- period (day/week/month/lifetime)
- period_start, period_end
- limit_amount, currency
- soft_threshold_percent, hard_threshold_percent
- is_active
- project_id, session_id, account_id (nullable FKs)
```

### budget_alerts
```sql
- id (PK, prefixed string)
- budget_id (FK)
- alert_type (soft_threshold, hard_threshold)
- amount_at_alert
- percent_used_at_alert
- triggered_at
- acknowledged_at
```

### quota_resets
```sql
- id (PK, prefixed string)
- account_id (FK)
- reset_at
- tokens_used_before_reset
- requests_used_before_reset
- period
```

## Integration Points

### BalanceTracker
Balance checks automatically record usage:
- Source: "balance_check"
- Confidence: "inferred" or "reported" based on API response
- Updates account quota usage

### Router
API calls through router record usage:
- Parse response for token counts
- Calculate costs using price tables
- Record with source="official_api"

### Scheduler
Automatic quota resets run hourly:
- Find accounts needing reset
- Create QuotaReset record
- Update account.quota_reset_at

## Best Practices

1. **Always specify currency** for cost-based budgets
2. **Set soft threshold** below hard threshold (e.g. 80% / 100%)
3. **Use appropriate period** for quota type (hourly for rate limits, daily for usage)
4. **Log reset events** for audit trail
5. **Check quota before routing** to prevent overages
6. **Monitor budget alerts** for cost control

## Testing

Run the test suite:
```bash
source venv/bin/activate
pytest tests/test_usage_service.py -v
```

Tests cover:
- Usage recording (tokens, costs, metadata)
- Usage aggregation (by provider, model, time range)
- Budget creation and updates
- Budget status calculation
- Threshold detection (soft/hard)
- Quota management (tokens, requests)
- Quota resets

## Troubleshooting

### Quota not resetting
Check:
1. Scheduler is running: `ps aux | grep scheduler`
2. Account has `quota_reset_at` set
3. Logs for reset job errors: `tail -f logs/orchestrator.log`

### Budget status incorrect
Check:
1. Period dates (period_start / period_end)
2. Usage records in that period
3. Budget resource_type matches usage records

### Usage not recorded
Check:
1. UsageService is called after API requests
2. Database connection is working
3. Required fields are provided (observed_at, source, confidence_status)
