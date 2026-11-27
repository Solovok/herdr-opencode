"""Usage tracking service."""

from sqlalchemy.orm import Session
from sqlalchemy import and_, func, or_
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, List, Dict
import uuid

from app.models.usage import (
    UsageRecord, Budget, BudgetAlert, QuotaReset,
    UsageSource, ConfidenceStatus, BudgetType, ResourceType, ThresholdType
)
from app.models.providers import Account, QuotaType
from app.schemas.usage import (
    UsageRecordCreate, UsageSummary, BudgetCreate, BudgetUpdate,
    BudgetStatus, QuotaStatus
)


class UsageService:
    """Service for tracking usage and managing budgets."""

    def __init__(self, db: Session):
        self.db = db

    # ============ Usage Recording ============

    def record_usage(self, usage: UsageRecordCreate) -> UsageRecord:
        """Record AI model usage."""
        record = UsageRecord(
            id=f"usage_{uuid.uuid4().hex[:16]}",
            session_id=usage.session_id,
            project_id=usage.project_id,
            provider_id=usage.provider_id,
            account_id=usage.account_id,
            model_id=usage.model_id,
            tokens_input=usage.tokens_input,
            tokens_output=usage.tokens_output,
            tokens_cached=usage.tokens_cached,
            tokens_reasoning=usage.tokens_reasoning,
            requests_count=usage.requests_count,
            cost_amount=usage.cost_amount,
            currency=usage.currency,
            source=UsageSource(usage.source),
            confidence_status=ConfidenceStatus(usage.confidence_status),
            observed_at=usage.observed_at
        )
        self.db.add(record)
        self.db.flush()
        self._evaluate_budgets(usage)
        self._evaluate_quota(usage)
        self.db.commit()
        self.db.refresh(record)
        return record

    def _evaluate_budgets(self, usage: UsageRecordCreate) -> None:
        """Create budget alerts and session events when thresholds are crossed."""
        budgets = (
            self.db.query(Budget)
            .filter(
                Budget.is_active == True,  # noqa: E712 - SQLAlchemy expression
                or_(
                    Budget.budget_type == BudgetType.GLOBAL,
                    and_(
                        Budget.budget_type == BudgetType.PROJECT,
                        Budget.project_id == usage.project_id,
                    ),
                    and_(
                        Budget.budget_type == BudgetType.SESSION,
                        Budget.session_id == usage.session_id,
                    ),
                    and_(
                        Budget.budget_type == BudgetType.ACCOUNT,
                        Budget.account_id == usage.account_id,
                    ),
                    and_(
                        Budget.budget_type == BudgetType.PROVIDER,
                        Budget.provider_id == usage.provider_id,
                    ),
                    and_(
                        Budget.budget_type == BudgetType.MODEL,
                        Budget.model_id == usage.model_id,
                    ),
                ),
            )
            .all()
        )

        for budget in budgets:
            status = self.get_budget_status(budget.id)
            if not status:
                continue

            threshold = None
            event_type = None
            if status.is_hard_threshold_exceeded:
                threshold = ThresholdType.HARD
                event_type = "session.budget_hard_threshold_reached"
            elif status.is_soft_threshold_exceeded:
                threshold = ThresholdType.SOFT
                event_type = "session.budget_soft_threshold_reached"
            if not threshold:
                continue

            already = (
                self.db.query(BudgetAlert)
                .filter(
                    BudgetAlert.budget_id == budget.id,
                    BudgetAlert.threshold_type == threshold,
                    BudgetAlert.resolved_at.is_(None),
                )
                .first()
            )
            if already:
                continue

            alert = BudgetAlert(
                id=f"alert_{uuid.uuid4().hex[:16]}",
                budget_id=budget.id,
                threshold_type=threshold,
                spent_amount=status.spent_amount,
                limit_amount=budget.limit_amount,
                percent_used=status.percent_used,
            )
            self.db.add(alert)

            if usage.session_id:
                from app.services.session_manager import SessionManager

                payload = {
                    "session_id": usage.session_id,
                    "budget_id": budget.id,
                    "budget_name": budget.name,
                    "threshold": threshold.value,
                    "spent_amount": float(status.spent_amount),
                    "limit_amount": float(budget.limit_amount),
                    "percent_used": status.percent_used,
                }
                manager = SessionManager(self.db)
                manager.record_event(usage.session_id, event_type, payload)
                manager.record_event(
                    usage.session_id, "session.budget_warning", payload
                )

    def _evaluate_quota(self, usage: UsageRecordCreate) -> None:
        """Emit an event when an account quota is exhausted."""
        if not usage.account_id or not usage.session_id:
            return

        status = self.get_quota_status(usage.account_id)
        if not status or status.quota_remaining is None or status.quota_remaining > 0:
            return

        from app.services.session_manager import SessionManager

        SessionManager(self.db).record_event(
            usage.session_id,
            "session.quota_exhausted",
            {
                "session_id": usage.session_id,
                "account_id": usage.account_id,
                "quota_type": status.quota_type,
                "quota_limit": status.quota_limit,
                "quota_used": status.quota_used,
            },
        )


    def get_usage_records(
        self,
        session_id: Optional[str] = None,
        account_id: Optional[str] = None,
        project_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 100
    ) -> List[UsageRecord]:
        """Get usage records with filters."""
        query = self.db.query(UsageRecord)

        if session_id:
            query = query.filter(UsageRecord.session_id == session_id)
        if account_id:
            query = query.filter(UsageRecord.account_id == account_id)
        if project_id:
            query = query.filter(UsageRecord.project_id == project_id)
        if start_time:
            query = query.filter(UsageRecord.observed_at >= start_time)
        if end_time:
            query = query.filter(UsageRecord.observed_at <= end_time)

        return query.order_by(UsageRecord.observed_at.desc()).limit(limit).all()

    def get_usage_summary(
        self,
        account_id: Optional[str] = None,
        project_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> UsageSummary:
        """Get aggregated usage summary."""
        query = self.db.query(UsageRecord)

        if account_id:
            query = query.filter(UsageRecord.account_id == account_id)
        if project_id:
            query = query.filter(UsageRecord.project_id == project_id)
        if start_time:
            query = query.filter(UsageRecord.observed_at >= start_time)
        if end_time:
            query = query.filter(UsageRecord.observed_at <= end_time)

        records = query.all()

        total_tokens = sum(
            (r.tokens_input or 0) + (r.tokens_output or 0) +
            (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
            for r in records
        )

        total_cost = sum(r.cost_amount for r in records if r.cost_amount is not None)
        total_requests = sum(r.requests_count for r in records)

        # Group by provider and model
        by_provider: Dict[str, Dict] = {}
        by_model: Dict[str, Dict] = {}
        by_day: Dict[str, Dict] = {}

        for r in records:
            if r.provider_id:
                if r.provider_id not in by_provider:
                    by_provider[r.provider_id] = {"tokens": 0, "cost": Decimal(0), "requests": 0}
                by_provider[r.provider_id]["tokens"] += (
                    (r.tokens_input or 0) + (r.tokens_output or 0) +
                    (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
                )
                if r.cost_amount:
                    by_provider[r.provider_id]["cost"] += r.cost_amount
                by_provider[r.provider_id]["requests"] += r.requests_count

            if r.observed_at:
                day = r.observed_at.date().isoformat()
                if day not in by_day:
                    by_day[day] = {"tokens": 0, "cost": Decimal(0), "requests": 0}
                by_day[day]["tokens"] += (
                    (r.tokens_input or 0) + (r.tokens_output or 0) +
                    (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
                )
                if r.cost_amount:
                    by_day[day]["cost"] += r.cost_amount
                by_day[day]["requests"] += r.requests_count

            if r.model_id:
                if r.model_id not in by_model:
                    by_model[r.model_id] = {"tokens": 0, "cost": Decimal(0), "requests": 0}
                by_model[r.model_id]["tokens"] += (
                    (r.tokens_input or 0) + (r.tokens_output or 0) +
                    (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
                )
                if r.cost_amount:
                    by_model[r.model_id]["cost"] += r.cost_amount
                by_model[r.model_id]["requests"] += r.requests_count

        currency = records[0].currency if records and records[0].currency else None

        return UsageSummary(
            total_tokens=total_tokens if total_tokens > 0 else None,
            total_cost=Decimal(total_cost) if total_cost > 0 else None,
            currency=currency,
            total_requests=total_requests,
            period_start=start_time,
            period_end=end_time,
            by_provider=by_provider,
            by_model=by_model,
            by_day=by_day,
        )

    # ============ Budget Management ============

    def create_budget(self, budget: BudgetCreate) -> Budget:
        """Create a new budget."""
        db_budget = Budget(
            id=f"budget_{uuid.uuid4().hex[:16]}",
            name=budget.name,
            description=budget.description,
            budget_type=BudgetType(budget.budget_type),
            resource_type=ResourceType(budget.resource_type),
            period=budget.period,
            period_start=budget.period_start,
            period_end=budget.period_end,
            limit_amount=budget.limit_amount,
            currency=budget.currency,
            soft_threshold_percent=budget.soft_threshold_percent,
            hard_threshold_percent=budget.hard_threshold_percent,
            project_id=budget.project_id,
            account_id=budget.account_id,
            session_id=budget.session_id,
            provider_id=budget.provider_id,
            model_id=budget.model_id,
            is_active=True
        )
        self.db.add(db_budget)
        self.db.commit()
        self.db.refresh(db_budget)
        return db_budget

    def update_budget(self, budget_id: str, update: BudgetUpdate) -> Optional[Budget]:
        """Update an existing budget."""
        budget = self.db.query(Budget).filter(Budget.id == budget_id).first()
        if not budget:
            return None

        if update.name is not None:
            budget.name = update.name
        if update.description is not None:
            budget.description = update.description
        if update.limit_amount is not None:
            budget.limit_amount = update.limit_amount
        if update.soft_threshold_percent is not None:
            budget.soft_threshold_percent = update.soft_threshold_percent
        if update.hard_threshold_percent is not None:
            budget.hard_threshold_percent = update.hard_threshold_percent
        if update.is_active is not None:
            budget.is_active = update.is_active

        self.db.commit()
        self.db.refresh(budget)
        return budget

    def get_budget(self, budget_id: str) -> Optional[Budget]:
        """Get budget by ID."""
        return self.db.query(Budget).filter(Budget.id == budget_id).first()

    def list_budgets(
        self,
        budget_type: Optional[str] = None,
        is_active: Optional[bool] = None,
        project_id: Optional[str] = None,
        account_id: Optional[str] = None
    ) -> List[Budget]:
        """List budgets with filters."""
        query = self.db.query(Budget)

        if budget_type:
            query = query.filter(Budget.budget_type == BudgetType(budget_type))
        if is_active is not None:
            query = query.filter(Budget.is_active == is_active)
        if project_id:
            query = query.filter(Budget.project_id == project_id)
        if account_id:
            query = query.filter(Budget.account_id == account_id)

        return query.order_by(Budget.created_at.desc()).all()

    def get_budget_status(self, budget_id: str) -> Optional[BudgetStatus]:
        """Get current budget status with usage."""
        budget = self.get_budget(budget_id)
        if not budget:
            return None

        # Calculate spent amount based on resource type
        spent_amount = self._calculate_spent(budget)

        # TODO: Reserved amount tracking (Phase 8.3)
        reserved_amount = Decimal(0)

        remaining = budget.limit_amount - spent_amount - reserved_amount
        percent_used = int((spent_amount / budget.limit_amount) * 100) if budget.limit_amount > 0 else 0

        return BudgetStatus(
            budget=budget,
            spent_amount=spent_amount,
            reserved_amount=reserved_amount,
            remaining_amount=remaining,
            percent_used=percent_used,
            is_soft_threshold_exceeded=percent_used >= budget.soft_threshold_percent,
            is_hard_threshold_exceeded=percent_used >= budget.hard_threshold_percent,
            last_checked_at=datetime.utcnow()
        )

    def _calculate_spent(self, budget: Budget) -> Decimal:
        """Calculate spent amount for a budget based on resource type."""
        query = self.db.query(UsageRecord)

        # Apply budget scope filters
        if budget.project_id:
            query = query.filter(UsageRecord.project_id == budget.project_id)
        if budget.account_id:
            query = query.filter(UsageRecord.account_id == budget.account_id)
        if budget.session_id:
            query = query.filter(UsageRecord.session_id == budget.session_id)
        if budget.provider_id:
            query = query.filter(UsageRecord.provider_id == budget.provider_id)
        if budget.model_id:
            query = query.filter(UsageRecord.model_id == budget.model_id)

        # Apply period filters
        if budget.period_start:
            query = query.filter(UsageRecord.observed_at >= budget.period_start)
        if budget.period_end:
            query = query.filter(UsageRecord.observed_at <= budget.period_end)

        records = query.all()

        if budget.resource_type == ResourceType.COST:
            return Decimal(sum(r.cost_amount for r in records if r.cost_amount is not None))
        elif budget.resource_type == ResourceType.TOKENS:
            total = sum(
                (r.tokens_input or 0) + (r.tokens_output or 0) +
                (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
                for r in records
            )
            return Decimal(total)
        elif budget.resource_type == ResourceType.REQUESTS:
            return Decimal(sum(r.requests_count for r in records))

        return Decimal(0)

    # ============ Quota Management ============

    def get_quota_status(self, account_id: str) -> Optional[QuotaStatus]:
        """Get current quota status for an account."""
        account = self.db.query(Account).filter(Account.id == account_id).first()
        if not account or account.quota_type == QuotaType.NONE:
            return None

        # Calculate usage in current period
        if account.quota_reset_at:
            # Calculate from last reset to now
            last_reset = self._get_last_quota_reset(account_id)
            start_time = last_reset.reset_at if last_reset else None
        else:
            # No reset yet - count all usage for this account
            start_time = None

        usage_records = self.get_usage_records(
            account_id=account_id,
            start_time=start_time
        )

        if account.quota_type == QuotaType.TOKENS:
            quota_used = sum(
                (r.tokens_input or 0) + (r.tokens_output or 0) +
                (r.tokens_cached or 0) + (r.tokens_reasoning or 0)
                for r in usage_records
            )
            quota_limit = account.quota_tokens_limit
        elif account.quota_type == QuotaType.REQUESTS:
            quota_used = sum(r.requests_count for r in usage_records)
            quota_limit = account.quota_requests_limit
        else:
            quota_used = 0
            quota_limit = None

        quota_remaining = (quota_limit - quota_used) if quota_limit else None
        percent_used = int((quota_used / quota_limit) * 100) if quota_limit and quota_limit > 0 else None

        return QuotaStatus(
            account_id=account_id,
            quota_type=account.quota_type.value,
            quota_limit=quota_limit,
            quota_used=quota_used,
            quota_remaining=quota_remaining,
            quota_period=account.quota_period.value if account.quota_period else None,
            quota_reset_at=account.quota_reset_at,
            percent_used=percent_used
        )

    def reset_quota(self, account_id: str) -> QuotaReset:
        """Reset quota for an account and log it."""
        account = self.db.query(Account).filter(Account.id == account_id).first()
        if not account:
            raise ValueError(f"Account {account_id} not found")

        # Get current usage
        quota_status = self.get_quota_status(account_id)

        tokens_before = quota_status.quota_used if quota_status and quota_status.quota_type == 'tokens' else None
        requests_before = quota_status.quota_used if quota_status and quota_status.quota_type == 'requests' else None

        # Create reset log
        reset = QuotaReset(
            id=f"reset_{uuid.uuid4().hex[:16]}",
            account_id=account_id,
            reset_at=datetime.utcnow(),
            tokens_used_before_reset=tokens_before,
            requests_used_before_reset=requests_before
        )
        self.db.add(reset)

        # Update account reset time
        if account.quota_period:
            account.quota_reset_at = self._calculate_next_reset(account.quota_period)

        self.db.commit()
        self.db.refresh(reset)
        return reset

    def _get_last_quota_reset(self, account_id: str) -> Optional[QuotaReset]:
        """Get the last quota reset for an account."""
        return self.db.query(QuotaReset).filter(
            QuotaReset.account_id == account_id
        ).order_by(QuotaReset.reset_at.desc()).first()

    def _calculate_next_reset(self, period: str) -> datetime:
        """Calculate next quota reset time based on period."""
        now = datetime.utcnow()

        if period == 'hourly':
            return now + timedelta(hours=1)
        elif period == 'daily':
            return now + timedelta(days=1)
        elif period == 'weekly':
            return now + timedelta(weeks=1)
        elif period == 'monthly':
            # Approximate month as 30 days
            return now + timedelta(days=30)
        else:
            return now + timedelta(days=1)  # Default to daily
