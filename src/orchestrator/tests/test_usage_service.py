"""Tests for usage tracking service."""

from datetime import datetime, timedelta
from decimal import Decimal
import pytest

from app.services.usage_service import UsageService
from app.schemas.usage import UsageRecordCreate, BudgetCreate
from app.models.providers import Provider, Backend, Account, BackendType, PricingType, QuotaType, QuotaPeriod
from app.models.core import Project


@pytest.fixture
def test_provider(db_session):
    """Create test provider."""
    provider = Provider(
        id="prov_test001",
        name="Test Provider",
        display_name="Test Provider",
        auth_method="api_key"
    )
    db_session.add(provider)
    db_session.commit()
    return provider


@pytest.fixture
def test_backend(db_session, test_provider):
    """Create test backend."""
    backend = Backend(
        id="backend_test001",
        provider_id=test_provider.id,
        backend_type=BackendType.API,
        name="Test API"
    )
    db_session.add(backend)
    db_session.commit()
    return backend


@pytest.fixture
def test_account(db_session, test_provider, test_backend):
    """Create test account."""
    account = Account(
        id="acc_test001",
        provider_id=test_provider.id,
        backend_id=test_backend.id,
        label="Test Account",
        pricing_type=PricingType.PAID
    )
    db_session.add(account)
    db_session.commit()
    return account


@pytest.fixture
def test_project(db_session):
    """Create test project."""
    project = Project(
        id="proj_test001",
        name="Test Project",
        repo_url="https://github.com/test/test.git"
    )
    db_session.add(project)
    db_session.commit()
    return project


class TestUsageRecording:
    """Tests for usage recording."""

    def test_record_usage_basic(self, db_session, test_account):
        """Test basic usage recording."""
        service = UsageService(db_session)

        usage = UsageRecordCreate(
            account_id=test_account.id,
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

        assert record.id is not None
        assert record.id.startswith("usage_")
        assert record.account_id == test_account.id
        assert record.tokens_input == 1000
        assert record.tokens_output == 500
        assert record.cost_amount == Decimal("0.015")
        assert record.currency == "USD"

    def test_record_usage_with_cached_tokens(self, db_session):
        """Test recording usage with cached tokens."""
        service = UsageService(db_session)

        usage = UsageRecordCreate(
            model_id="claude-opus-4",
            tokens_input=1000,
            tokens_output=500,
            tokens_cached=200,
            tokens_reasoning=100,
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        )

        record = service.record_usage(usage)

        assert record.tokens_cached == 200
        assert record.tokens_reasoning == 100

    def test_get_usage_records_by_account(self, db_session, test_account):
        """Test filtering usage records by account."""
        service = UsageService(db_session)

        # Create multiple records
        for i in range(3):
            usage = UsageRecordCreate(
                account_id=test_account.id,
                tokens_input=1000 * (i + 1),
                tokens_output=500,
                source="official_api",
                confidence_status="reported",
                observed_at=datetime.utcnow()
            )
            service.record_usage(usage)

        records = service.get_usage_records(account_id=test_account.id)

        assert len(records) == 3
        # Should be ordered by observed_at descending
        assert records[0].tokens_input >= records[1].tokens_input

    def test_get_usage_records_time_filter(self, db_session):
        """Test filtering usage records by time range."""
        service = UsageService(db_session)

        now = datetime.utcnow()
        yesterday = now - timedelta(days=1)

        # Record from yesterday
        usage1 = UsageRecordCreate(
            tokens_input=1000,
            tokens_output=500,
            source="official_api",
            confidence_status="reported",
            observed_at=yesterday
        )
        service.record_usage(usage1)

        # Record from today
        usage2 = UsageRecordCreate(
            tokens_input=2000,
            tokens_output=500,
            source="official_api",
            confidence_status="reported",
            observed_at=now
        )
        service.record_usage(usage2)

        # Get only today's records
        records = service.get_usage_records(start_time=now - timedelta(hours=1))

        assert len(records) == 1
        assert records[0].tokens_input == 2000


class TestUsageSummary:
    """Tests for usage summary aggregation."""

    def test_usage_summary_tokens(self, db_session, test_account):
        """Test token aggregation in summary."""
        service = UsageService(db_session)

        # Record multiple usage entries
        for i in range(3):
            usage = UsageRecordCreate(
                account_id=test_account.id,
                tokens_input=1000 * (i + 1),
                tokens_output=500 * (i + 1),
                source="official_api",
                confidence_status="reported",
                observed_at=datetime.utcnow()
            )
            service.record_usage(usage)

        summary = service.get_usage_summary(account_id=test_account.id)

        # (1000+500) + (2000+1000) + (3000+1500) = 9000
        assert summary.total_tokens == 9000
        assert summary.total_requests == 3

    def test_usage_summary_cost(self, db_session, test_account):
        """Test cost aggregation in summary."""
        service = UsageService(db_session)

        costs = [Decimal("0.01"), Decimal("0.02"), Decimal("0.03")]
        for cost in costs:
            usage = UsageRecordCreate(
                account_id=test_account.id,
                tokens_input=1000,
                tokens_output=500,
                cost_amount=cost,
                currency="USD",
                source="official_api",
                confidence_status="reported",
                observed_at=datetime.utcnow()
            )
            service.record_usage(usage)

        summary = service.get_usage_summary(account_id=test_account.id)

        assert summary.total_cost == Decimal("0.06")
        assert summary.currency == "USD"

    def test_usage_summary_by_provider(self, db_session, test_provider):
        """Test grouping by provider in summary."""
        service = UsageService(db_session)

        # Record usage for provider
        usage = UsageRecordCreate(
            provider_id=test_provider.id,
            tokens_input=1000,
            tokens_output=500,
            cost_amount=Decimal("0.01"),
            currency="USD",
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        )
        service.record_usage(usage)

        summary = service.get_usage_summary()

        assert test_provider.id in summary.by_provider
        assert summary.by_provider[test_provider.id]["tokens"] == 1500
        assert summary.by_provider[test_provider.id]["cost"] == Decimal("0.01")


class TestBudgetManagement:
    """Tests for budget management."""

    def test_create_budget(self, db_session):
        """Test budget creation."""
        service = UsageService(db_session)

        budget = BudgetCreate(
            name="Monthly Cost Budget",
            budget_type="global",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("100.00"),
            currency="USD"
        )

        db_budget = service.create_budget(budget)

        assert db_budget.id is not None
        assert db_budget.id.startswith("budget_")
        assert db_budget.name == "Monthly Cost Budget"
        assert db_budget.limit_amount == Decimal("100.00")
        assert db_budget.is_active is True

    def test_update_budget(self, db_session):
        """Test budget update."""
        service = UsageService(db_session)

        # Create budget
        budget = service.create_budget(BudgetCreate(
            name="Test Budget",
            budget_type="global",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("100.00"),
            currency="USD"
        ))

        # Update it
        from app.schemas.usage import BudgetUpdate
        updated = service.update_budget(
            budget.id,
            BudgetUpdate(
                name="Updated Budget",
                limit_amount=Decimal("200.00")
            )
        )

        assert updated is not None
        assert updated.name == "Updated Budget"
        assert updated.limit_amount == Decimal("200.00")

    def test_list_budgets_filter(self, db_session, test_project):
        """Test filtering budgets."""
        service = UsageService(db_session)

        # Create global budget
        service.create_budget(BudgetCreate(
            name="Global Budget",
            budget_type="global",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("100.00")
        ))

        # Create project budget
        service.create_budget(BudgetCreate(
            name="Project Budget",
            budget_type="project",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("50.00"),
            project_id=test_project.id
        ))

        # List all budgets
        all_budgets = service.list_budgets()
        assert len(all_budgets) == 2

        # List only project budgets
        project_budgets = service.list_budgets(budget_type="project")
        assert len(project_budgets) == 1
        assert project_budgets[0].name == "Project Budget"

    def test_budget_status_calculation(self, db_session):
        """Test budget status calculation."""
        service = UsageService(db_session)

        # Create budget
        budget = service.create_budget(BudgetCreate(
            name="Test Budget",
            budget_type="global",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("10.00"),
            currency="USD",
            soft_threshold_percent=80,
            hard_threshold_percent=100
        ))

        # Record usage (80% of budget)
        service.record_usage(UsageRecordCreate(
            cost_amount=Decimal("8.00"),
            currency="USD",
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        ))

        status = service.get_budget_status(budget.id)

        assert status is not None
        assert status.spent_amount == Decimal("8.00")
        assert status.remaining_amount == Decimal("2.00")
        assert status.percent_used == 80
        assert status.is_soft_threshold_exceeded is True
        assert status.is_hard_threshold_exceeded is False

    def test_budget_hard_limit_exceeded(self, db_session):
        """Test hard limit detection."""
        service = UsageService(db_session)

        # Create budget
        budget = service.create_budget(BudgetCreate(
            name="Test Budget",
            budget_type="global",
            resource_type="cost",
            period="month",
            limit_amount=Decimal("10.00"),
            currency="USD"
        ))

        # Exceed budget
        service.record_usage(UsageRecordCreate(
            cost_amount=Decimal("12.00"),
            currency="USD",
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        ))

        status = service.get_budget_status(budget.id)

        assert status.percent_used == 120
        assert status.is_hard_threshold_exceeded is True


class TestQuotaManagement:
    """Tests for quota management."""

    def test_quota_status_tokens(self, db_session, test_provider, test_backend):
        """Test token quota status."""
        # Create account with token quota
        account = Account(
            id="acc_quota001",
            provider_id=test_provider.id,
            backend_id=test_backend.id,
            label="Free Tier Account",
            pricing_type=PricingType.FREE,
            quota_type=QuotaType.TOKENS,
            quota_tokens_limit=10000,
            quota_period=QuotaPeriod.DAILY
        )
        db_session.add(account)
        db_session.commit()
        db_session.refresh(account)

        service = UsageService(db_session)

        # Record usage
        record = service.record_usage(UsageRecordCreate(
            account_id=account.id,
            tokens_input=3000,
            tokens_output=2000,
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        ))

        # Debug: check that record was created
        assert record is not None
        assert record.tokens_input == 3000
        assert record.tokens_output == 2000

        # Debug: check usage records are retrieved
        records = service.get_usage_records(account_id=account.id)
        assert len(records) > 0, "No usage records found"
        print(f"DEBUG: Found {len(records)} usage records")
        for r in records:
            print(f"  tokens_input={r.tokens_input}, tokens_output={r.tokens_output}")

        quota = service.get_quota_status(account.id)

        assert quota is not None
        assert quota.quota_type == "tokens"
        assert quota.quota_limit == 10000
        assert quota.quota_used == 5000
        assert quota.quota_remaining == 5000
        assert quota.percent_used == 50

    def test_quota_status_requests(self, db_session, test_provider, test_backend):
        """Test request quota status."""
        # Create account with request quota
        account = Account(
            id="acc_quota002",
            provider_id=test_provider.id,
            backend_id=test_backend.id,
            label="Limited Account",
            pricing_type=PricingType.FREE,
            quota_type=QuotaType.REQUESTS,
            quota_requests_limit=100,
            quota_period=QuotaPeriod.HOURLY
        )
        db_session.add(account)
        db_session.commit()

        service = UsageService(db_session)

        # Record multiple requests
        for _ in range(30):
            service.record_usage(UsageRecordCreate(
                account_id=account.id,
                tokens_input=100,
                tokens_output=50,
                requests_count=1,
                source="official_api",
                confidence_status="reported",
                observed_at=datetime.utcnow()
            ))

        quota = service.get_quota_status(account.id)

        assert quota.quota_type == "requests"
        assert quota.quota_limit == 100
        assert quota.quota_used == 30
        assert quota.quota_remaining == 70

    def test_reset_quota(self, db_session, test_provider, test_backend):
        """Test quota reset."""
        # Create account with quota
        account = Account(
            id="acc_quota003",
            provider_id=test_provider.id,
            backend_id=test_backend.id,
            label="Test Account",
            pricing_type=PricingType.FREE,
            quota_type=QuotaType.TOKENS,
            quota_tokens_limit=10000,
            quota_period=QuotaPeriod.DAILY
        )
        db_session.add(account)
        db_session.commit()

        service = UsageService(db_session)

        # Record usage
        service.record_usage(UsageRecordCreate(
            account_id=account.id,
            tokens_input=5000,
            tokens_output=3000,
            source="official_api",
            confidence_status="reported",
            observed_at=datetime.utcnow()
        ))

        # Reset quota
        reset = service.reset_quota(account.id)

        assert reset.id is not None
        assert reset.account_id == account.id
        assert reset.tokens_used_before_reset == 8000

        # Check quota_reset_at was updated
        db_session.refresh(account)
        assert account.quota_reset_at is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestProviderModelBudgets:
    def test_provider_budget_scopes_usage(self, db_session, test_provider):
        service = UsageService(db_session)
        budget = service.create_budget(
            BudgetCreate(
                name="Go provider budget",
                budget_type="provider",
                resource_type="cost",
                period="month",
                limit_amount=Decimal("10.00"),
                currency="USD",
                provider_id=test_provider.id,
            )
        )
        service.record_usage(
            UsageRecordCreate(
                provider_id=test_provider.id,
                model_id="model-1",
                cost_amount=Decimal("6.00"),
                currency="USD",
                source="manual",
                confidence_status="reported",
                observed_at=datetime.utcnow(),
            )
        )
        status = service.get_budget_status(budget.id)
        assert status is not None
        assert status.spent_amount == Decimal("6.00")
        assert status.percent_used == 60

    def test_model_budget_scopes_usage(self, db_session, test_provider):
        service = UsageService(db_session)
        budget = service.create_budget(
            BudgetCreate(
                name="Model budget",
                budget_type="model",
                resource_type="cost",
                period="month",
                limit_amount=Decimal("10.00"),
                currency="USD",
                model_id="model-1",
            )
        )
        service.record_usage(
            UsageRecordCreate(
                provider_id=test_provider.id,
                model_id="model-1",
                cost_amount=Decimal("2.00"),
                currency="USD",
                source="manual",
                confidence_status="reported",
                observed_at=datetime.utcnow(),
            )
        )
        status = service.get_budget_status(budget.id)
        assert status is not None
        assert status.spent_amount == Decimal("2.00")
