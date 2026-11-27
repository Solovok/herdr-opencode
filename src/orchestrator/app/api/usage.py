"""Usage tracking and budget API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime

from app.db.session import get_db
from app.services.usage_service import UsageService
from app.schemas.usage import (
    UsageRecordCreate, UsageRecordResponse, UsageSummary,
    BudgetCreate, BudgetUpdate, BudgetResponse, BudgetStatus,
    QuotaStatus, QuotaResetResponse
)

router = APIRouter(prefix="/usage", tags=["usage"])


# ============ Usage Records ============

@router.post("/records", response_model=UsageRecordResponse, status_code=201)
def create_usage_record(
    usage: UsageRecordCreate,
    db: Session = Depends(get_db)
):
    """Record AI model usage."""
    service = UsageService(db)
    record = service.record_usage(usage)
    return record


@router.get("/records", response_model=List[UsageRecordResponse])
def list_usage_records(
    session_id: Optional[str] = Query(None),
    account_id: Optional[str] = Query(None),
    project_id: Optional[str] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """Get usage records with filters."""
    service = UsageService(db)
    records = service.get_usage_records(
        session_id=session_id,
        account_id=account_id,
        project_id=project_id,
        start_time=start_time,
        end_time=end_time,
        limit=limit
    )
    return records


@router.get("/summary", response_model=UsageSummary)
def get_usage_summary(
    account_id: Optional[str] = Query(None),
    project_id: Optional[str] = Query(None),
    start_time: Optional[datetime] = Query(None),
    end_time: Optional[datetime] = Query(None),
    db: Session = Depends(get_db)
):
    """Get aggregated usage summary."""
    service = UsageService(db)
    summary = service.get_usage_summary(
        account_id=account_id,
        project_id=project_id,
        start_time=start_time,
        end_time=end_time
    )
    return summary


# ============ Budgets ============

@router.post("/budgets", response_model=BudgetResponse, status_code=201)
def create_budget(
    budget: BudgetCreate,
    db: Session = Depends(get_db)
):
    """Create a new budget."""
    service = UsageService(db)
    db_budget = service.create_budget(budget)
    return db_budget


@router.get("/budgets", response_model=List[BudgetResponse])
def list_budgets(
    budget_type: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    project_id: Optional[str] = Query(None),
    account_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """List budgets with filters."""
    service = UsageService(db)
    budgets = service.list_budgets(
        budget_type=budget_type,
        is_active=is_active,
        project_id=project_id,
        account_id=account_id
    )
    return budgets


@router.get("/budgets/{budget_id}", response_model=BudgetResponse)
def get_budget(
    budget_id: str,
    db: Session = Depends(get_db)
):
    """Get budget by ID."""
    service = UsageService(db)
    budget = service.get_budget(budget_id)
    if not budget:
        raise HTTPException(status_code=404, detail=f"Budget {budget_id} not found")
    return budget


@router.put("/budgets/{budget_id}", response_model=BudgetResponse)
def update_budget(
    budget_id: str,
    update: BudgetUpdate,
    db: Session = Depends(get_db)
):
    """Update an existing budget."""
    service = UsageService(db)
    budget = service.update_budget(budget_id, update)
    if not budget:
        raise HTTPException(status_code=404, detail=f"Budget {budget_id} not found")
    return budget


@router.get("/budgets/{budget_id}/status", response_model=BudgetStatus)
def get_budget_status(
    budget_id: str,
    db: Session = Depends(get_db)
):
    """Get current budget status with usage."""
    service = UsageService(db)
    status = service.get_budget_status(budget_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Budget {budget_id} not found")
    return status


# ============ Quotas ============

@router.get("/accounts/{account_id}/quota", response_model=QuotaStatus)
def get_account_quota(
    account_id: str,
    db: Session = Depends(get_db)
):
    """Get current quota status for an account."""
    service = UsageService(db)
    quota = service.get_quota_status(account_id)
    if not quota:
        raise HTTPException(
            status_code=404,
            detail=f"Account {account_id} not found or has no quota"
        )
    return quota


@router.post("/accounts/{account_id}/quota/reset", response_model=QuotaResetResponse)
def reset_account_quota(
    account_id: str,
    db: Session = Depends(get_db)
):
    """Reset quota for an account (manual reset)."""
    service = UsageService(db)
    try:
        reset = service.reset_quota(account_id)
        return reset
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
