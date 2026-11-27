# Testing Guide for Phase 8

## Quick Setup

**One-command setup** (requires sudo for postgres user):

```bash
cd doc/work/phase_8
./SETUP_TESTS.sh
```

Then run tests:

```bash
cd ../../../src/orchestrator
source venv/bin/activate
pytest tests/test_usage_service.py -v
```

## Prerequisites

Phase 8 tests require a PostgreSQL database. Here's how to set it up.

## PostgreSQL Setup

### Option 1: Local PostgreSQL Installation

#### Install PostgreSQL
```bash
# Ubuntu/Debian
sudo apt update
sudo apt install postgresql postgresql-contrib

# Start service
sudo systemctl start postgresql
sudo systemctl enable postgresql
```

#### Create Database and User
```bash
# Switch to postgres user
sudo -u postgres psql

# In psql console:
CREATE USER herdr WITH PASSWORD 'herdr_password';
CREATE DATABASE herdr_orchestrator OWNER herdr;
CREATE DATABASE herdr_test OWNER herdr;
GRANT ALL PRIVILEGES ON DATABASE herdr_orchestrator TO herdr;
GRANT ALL PRIVILEGES ON DATABASE herdr_test TO herdr;
\q
```

#### Verify Connection
```bash
PGPASSWORD=herdr_password psql -U herdr -h localhost -d herdr_orchestrator -c "SELECT version();"
PGPASSWORD=herdr_password psql -U herdr -h localhost -d herdr_test -c "SELECT version();"
```

### Option 2: Docker PostgreSQL

#### Start PostgreSQL Container
```bash
docker run -d \
  --name herdr-postgres \
  -e POSTGRES_USER=herdr \
  -e POSTGRES_PASSWORD=herdr_password \
  -e POSTGRES_DB=herdr_orchestrator \
  -p 5432:5432 \
  postgres:15-alpine

# Create test database
docker exec herdr-postgres psql -U herdr -c "CREATE DATABASE herdr_test;"
```

#### Stop/Start Container
```bash
docker stop herdr-postgres
docker start herdr-postgres
```

## Running Tests

### Setup Environment
```bash
cd src/orchestrator
source venv/bin/activate

# Ensure dependencies are installed
pip install -r requirements.txt
```

### Run All Phase 8 Tests
```bash
pytest tests/test_usage_service.py -v
```

### Run Specific Test
```bash
pytest tests/test_usage_service.py::test_record_usage_basic -v
```

### Run with Coverage
```bash
pytest tests/test_usage_service.py --cov=app.services.usage_service --cov-report=html
open htmlcov/index.html
```

## Test Database Configuration

Tests use these connection details:
- **URL**: `postgresql://herdr_user:herdr_pass@localhost/herdr_test`
- **Database**: `herdr_test`
- **User**: `herdr_user` (Note: different from production user `herdr`)
- **Password**: `herdr_pass`

### Update Test Credentials

If you need different credentials, edit `tests/test_usage_service.py`:

```python
TEST_DATABASE_URL = "postgresql://your_user:your_password@localhost/herdr_test"
```

## Troubleshooting

### Connection Refused
```bash
# Check if PostgreSQL is running
sudo systemctl status postgresql

# Check if port 5432 is open
ss -tlnp | grep 5432
```

### Authentication Failed
```bash
# Edit pg_hba.conf to allow password authentication
sudo nano /etc/postgresql/*/main/pg_hba.conf

# Change this line:
local   all             all                                     peer

# To:
local   all             all                                     md5

# Restart PostgreSQL
sudo systemctl restart postgresql
```

### Database Does Not Exist
```bash
# Create databases manually
PGPASSWORD=herdr_password psql -U herdr -h localhost postgres -c "CREATE DATABASE herdr_orchestrator;"
PGPASSWORD=herdr_password psql -U herdr -h localhost postgres -c "CREATE DATABASE herdr_test;"
```

### Permission Denied
```bash
# Grant all privileges
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE herdr_test TO herdr;"
```

## Test Coverage

Current test suite covers:

### Usage Recording
- ✅ Basic usage recording
- ✅ Recording with cached tokens
- ✅ Recording with all token types (input, output, cached, reasoning)
- ✅ Filtering by account
- ✅ Filtering by time range

### Usage Aggregation
- ✅ Total tokens calculation
- ✅ Total cost calculation
- ✅ Aggregation by provider
- ✅ Aggregation by model

### Budget Management
- ✅ Budget creation
- ✅ Budget updates
- ✅ Budget status calculation
- ✅ Soft threshold detection
- ✅ Hard threshold exceeded detection

### Quota Management
- ✅ Token-based quota status
- ✅ Request-based quota status
- ✅ Quota reset functionality
- ✅ Reset history tracking

## Expected Test Results

All 15+ tests should pass:

```
tests/test_usage_service.py::test_record_usage_basic PASSED
tests/test_usage_service.py::test_record_usage_with_cached_tokens PASSED
tests/test_usage_service.py::test_get_usage_records_by_account PASSED
tests/test_usage_service.py::test_get_usage_records_by_time_range PASSED
tests/test_usage_service.py::test_usage_summary_aggregation PASSED
tests/test_usage_service.py::test_create_budget PASSED
tests/test_usage_service.py::test_update_budget PASSED
tests/test_usage_service.py::test_budget_status_within_limits PASSED
tests/test_usage_service.py::test_budget_status_soft_threshold PASSED
tests/test_usage_service.py::test_budget_status_hard_threshold PASSED
tests/test_usage_service.py::test_quota_status_tokens PASSED
tests/test_usage_service.py::test_quota_status_requests PASSED
tests/test_usage_service.py::test_reset_quota PASSED
... (15+ tests total)

================ X passed in Y.YYs ================
```

## What to Do When Tests Fail

1. **Check Database Connection**: Verify PostgreSQL is running and accessible
2. **Check Credentials**: Ensure test database user has correct permissions
3. **Check Schema**: Run migrations on test database if needed
4. **Check Test Data**: Fixtures create fresh data for each test
5. **Check Logs**: Look for SQL errors or constraint violations

## Running Tests Without PostgreSQL

If you cannot set up PostgreSQL immediately, you can:

1. **Use SQLite for Development** (limited compatibility):
   ```python
   TEST_DATABASE_URL = "sqlite:///./test.db"
   ```
   Note: Some PostgreSQL-specific features may not work.

2. **Mock the Database** (for unit testing only):
   Use pytest mocks to test business logic without DB.

3. **Skip Tests Temporarily**:
   ```bash
   pytest -k "not usage_service"
   ```

## CI/CD Integration

For automated testing in CI/CD:

```yaml
# .github/workflows/test.yml
services:
  postgres:
    image: postgres:15
    env:
      POSTGRES_USER: herdr_user
      POSTGRES_PASSWORD: herdr_pass
      POSTGRES_DB: herdr_test
    options: >-
      --health-cmd pg_isready
      --health-interval 10s
      --health-timeout 5s
      --health-retries 5

steps:
  - name: Run tests
    run: |
      cd src/orchestrator
      pytest tests/test_usage_service.py -v
```

## Next Steps

Once PostgreSQL is set up and tests pass:

1. Run full test suite: `pytest -v`
2. Check coverage: `pytest --cov`
3. Add integration tests with Router
4. Add performance tests for usage aggregation
5. Add concurrent quota update tests
