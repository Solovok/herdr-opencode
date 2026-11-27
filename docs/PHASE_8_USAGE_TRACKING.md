# Phase 8: Usage Tracking & Budget Management Guide

Quick reference guide for using the usage tracking and budget management features in Herdr orchestrator.

## Quick Start

### View Recent Usage
```bash
cd src/orchestrator
source venv/bin/activate
./cli.py usage records --days 7
```

### Check Account Quota
```bash
./cli.py usage quota acc_your_account_id
```

### View Usage Summary
```bash
./cli.py usage summary --days 30
```

### Create a Budget
```bash
./cli.py usage create-budget \
  --name "Monthly Budget" \
  --type global \
  --resource cost \
  --period month \
  --limit 100.00
```

## API Quick Reference

### Record Usage
```bash
POST /api/v1/usage/records
Content-Type: application/json

{
  "account_id": "acc_anthropic_001",
  "model_id": "claude-opus-4",
  "tokens_input": 1000,
  "tokens_output": 500,
  "cost_amount": 0.015,
  "currency": "USD",
  "source": "official_api",
  "confidence_status": "reported"
}
```

### Get Usage Records
```bash
GET /api/v1/usage/records?days=7&account_id=acc_anthropic_001
```

### Get Usage Summary
```bash
GET /api/v1/usage/summary?days=30
```

### Create Budget
```bash
POST /api/v1/usage/budgets
Content-Type: application/json

{
  "name": "Project Alpha Budget",
  "budget_type": "project",
  "resource_type": "cost",
  "period": "month",
  "limit_amount": 500.00,
  "currency": "USD",
  "soft_threshold_percent": 80,
  "hard_threshold_percent": 100,
  "project_id": "proj_alpha"
}
```

### Get Budget Status
```bash
GET /api/v1/usage/budgets/{budget_id}/status
```

### Check Quota Status
```bash
GET /api/v1/usage/quotas/{account_id}
```

### Reset Quota
```bash
POST /api/v1/usage/quotas/{account_id}/reset
```

## Python API Examples

### Record Usage in Code
```python
from app.services.usage_service import UsageService
from app.schemas.usage import UsageRecordCreate
from decimal import Decimal
from datetime import datetime

service = UsageService(db)

usage = UsageRecordCreate(
    account_id="acc_anthropic_001",
    model_id="claude-opus-4",
    tokens_input=1000,
    tokens_output=500,
    cost_amount=Decimal("0.015"),
    currency="USD",
    source="official_api",
    confidence_status="reported",
    observed_at=datetime.utcnow()
)

record = service.record_usage(usage)
```

### Check Budget Before API Call
```python
status = service.get_budget_status(budget_id)

if status.is_hard_threshold_exceeded:
    raise Exception("Budget limit exceeded!")
elif status.is_soft_threshold_exceeded:
    logger.warning(f"Budget at {status.percent_used}%")

# Proceed with API call...
```

### Check Quota Before Routing
```python
quota = service.get_quota_status(account_id)

if quota.quota_remaining <= 0:
    # Try different account or wait for reset
    raise Exception(f"Quota exhausted. Resets at {quota.quota_reset_at}")

# Route to this account...
```

## Key Concepts

### Budget Types
- **global**: All usage across orchestrator
- **project**: Specific project only
- **session**: Single coding session
- **account**: Specific provider account

### Resource Types
- **cost**: Track spending in currency
- **tokens**: Track token usage
- **requests**: Track API call count

### Budget Periods
- **day**: Resets daily at midnight UTC
- **week**: Resets Monday UTC
- **month**: Resets 1st of month UTC
- **lifetime**: Never resets

### Quota Types
- **tokens**: Token-based quota (free tiers)
- **requests**: Request-based quota (rate limits)
- **none**: No quota (paid accounts)

### Usage Sources
- **official_api**: From provider API response
- **estimate**: Calculated estimate
- **balance_check**: From balance/usage API

### Confidence Levels
- **reported**: Official data from provider
- **estimated**: Calculated from model pricing
- **inferred**: Derived from indirect sources

## Background Jobs

The quota reset job runs automatically every hour:
- Checks accounts with `quota_reset_at <= now`
- Resets quota and creates history record
- Updates `quota_reset_at` for next period

No manual intervention needed for automatic resets.

## Detailed Documentation

For complete documentation, see:
- **[work/phase_8/README.md](./work/phase_8/README.md)** - Phase 8 overview
- **[work/phase_8/usage_tracking.md](./work/phase_8/usage_tracking.md)** - Complete feature guide
- **[work/phase_8/TESTING.md](./work/phase_8/TESTING.md)** - PostgreSQL setup & testing

## Integration with Other Phases

### Phase 6: Accounts & Credentials
- Accounts now have quota fields
- GET `/api/v1/accounts/{id}` includes quota info

### Phase 7: Balance Tracker
- Balance checks can record usage
- Use `source="balance_check"`

### Phase 9: Router (Future)
- Router will check quotas before routing
- Automatic usage recording after API calls
- Budget enforcement at routing layer

## Troubleshooting

### "Database connection failed"
Ensure PostgreSQL is running:
```bash
sudo systemctl status postgresql
```

### "Quota not resetting"
Check scheduler is running in application logs:
```bash
tail -f logs/orchestrator.log | grep "quota reset"
```

### "Budget status shows wrong amount"
Verify budget period dates and usage records fall within period:
```bash
./cli.py usage budget-info {budget_id}
```

## Testing

Tests require PostgreSQL setup. See [work/phase_8/TESTING.md](./work/phase_8/TESTING.md) for complete testing guide.

Quick test run:
```bash
cd src/orchestrator
source venv/bin/activate

# Setup test database (first time only)
PGPASSWORD=herdr_password psql -U herdr -h localhost postgres -c "CREATE DATABASE herdr_test;"

# Run tests
pytest tests/test_usage_service.py -v
```

## Status

✅ **Implemented**: All core features  
⚠️ **Testing**: Requires PostgreSQL setup  
📝 **Documentation**: Complete  
🚀 **Ready for**: Integration with Router
