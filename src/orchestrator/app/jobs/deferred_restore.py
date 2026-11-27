"""Restore archived sessions when their deferred target becomes available."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.core import DeferredRestore, LogicalSession, SessionSnapshot
from app.services.herdr_service import HerdrNotConfiguredError, HerdrService
from app.services.session_manager import SessionManager
from app.services.snapshot_service import SnapshotService

logger = logging.getLogger(__name__)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _due_intent_ids() -> list[str]:
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        rows = (
            db.query(DeferredRestore)
            .filter(
                DeferredRestore.state == "pending",
                DeferredRestore.auto_restore.is_(True),
            )
            .order_by(DeferredRestore.created_at.asc())
            .all()
        )
        due: list[str] = []
        for intent in rows:
            next_at = _aware(intent.next_attempt_at)
            created = _aware(intent.created_at)
            if created and now - created > timedelta(
                days=settings.deferred_restore_ttl_days
            ):
                intent.state = "cancelled"
                intent.cancelled_at = now
                intent.last_error = "истёк срок ожидания"
                db.commit()
                continue
            if next_at is None or next_at <= now:
                due.append(intent.id)
        return due[:20]
    finally:
        db.close()


async def _restore_intent(intent_id: str) -> None:
    db = SessionLocal()
    try:
        intent = (
            db.query(DeferredRestore)
            .filter(DeferredRestore.id == intent_id)
            .first()
        )
        if intent is None or intent.state != "pending":
            return
        session = (
            db.query(LogicalSession)
            .filter(LogicalSession.id == intent.logical_session_id)
            .first()
        )
        snapshot = (
            db.query(SessionSnapshot)
            .filter(SessionSnapshot.id == intent.snapshot_id)
            .first()
        )
        if (
            session is None
            or snapshot is None
            or session.archived_at is None
        ):
            intent.state = "cancelled"
            intent.cancelled_at = datetime.now(timezone.utc)
            intent.last_error = "сессия или снимок больше не доступны"
            db.commit()
            return

        # Quick reachability probe: do not spend the full validation timeout
        # on a machine that is simply offline.
        try:
            await asyncio.wait_for(
                HerdrService(db).get_client(intent.target_machine_id).panes(),
                timeout=5.0,
            )
        except HerdrNotConfiguredError as exc:
            now = datetime.now(timezone.utc)
            intent.state = "failed"
            intent.attempts += 1
            intent.last_attempt_at = now
            intent.last_error = f"Herdr helper не настроен: {exc}"
            SessionManager(db).record_event(
                session.id,
                "session.deferred_restore_failed",
                {
                    "session_id": session.id,
                    "intent_id": intent.id,
                    "target_machine_id": intent.target_machine_id,
                    "error": intent.last_error,
                },
            )
            db.commit()
            logger.error(
                "deferred_restore_helper_not_configured",
                intent_id=intent.id,
                target=intent.target_machine_id,
                error=str(exc),
            )
            return
        except Exception as exc:  # noqa: BLE001
            now = datetime.now(timezone.utc)
            intent.attempts += 1
            intent.last_attempt_at = now
            intent.last_error = f"целевая машина недоступна: {exc}"
            intent.next_attempt_at = now + timedelta(
                seconds=settings.deferred_restore_target_retry_seconds
            )
            db.commit()
            logger.info(
                "deferred_restore_target_offline",
                intent_id=intent.id,
                target=intent.target_machine_id,
            )
            return

        service = SnapshotService(db)
        try:
            restored = await service.restore(
                session,
                intent.target_machine_id,
                "deferred-restore",
                snapshot_id=snapshot.id,
                target_dir=intent.target_dir,
                request_id=f"deferred:{intent.id}",
            )
        except Exception as exc:  # noqa: BLE001
            now = datetime.now(timezone.utc)
            intent = (
                db.query(DeferredRestore)
                .filter(DeferredRestore.id == intent_id)
                .first()
            )
            if intent is None:
                return
            intent.state = "failed"
            intent.attempts += 1
            intent.last_attempt_at = now
            intent.last_error = str(exc)
            intent.next_attempt_at = now + timedelta(
                seconds=settings.deferred_restore_retry_seconds
            )
            SessionManager(db).record_event(
                session.id,
                "session.deferred_restore_failed",
                {
                    "session_id": session.id,
                    "intent_id": intent.id,
                    "target_machine_id": intent.target_machine_id,
                    "error": str(exc),
                },
            )
            db.commit()
            logger.error(
                "deferred_restore_failed",
                intent_id=intent.id,
                target=intent.target_machine_id,
                error=str(exc),
            )
            return

        now = datetime.now(timezone.utc)
        intent = (
            db.query(DeferredRestore)
            .filter(DeferredRestore.id == intent_id)
            .first()
        )
        if intent is not None:
            intent.state = "completed"
            intent.completed_at = now
            intent.last_attempt_at = now
            intent.last_error = None
            SessionManager(db).record_event(
                session.id,
                "session.deferred_restore_completed",
                {
                    "session_id": session.id,
                    "intent_id": intent.id,
                    "snapshot_id": snapshot.id,
                    "target_machine_id": intent.target_machine_id,
                    "generation": restored.generation,
                },
            )
            db.commit()
        logger.info(
            "deferred_restore_completed",
            intent_id=intent_id,
            session_id=session.id,
            target=intent.target_machine_id if intent else None,
        )
    finally:
        db.close()


async def _process_due() -> None:
    due = _due_intent_ids()
    if not due:
        return
    semaphore = asyncio.Semaphore(4)

    async def one(intent_id: str) -> None:
        async with semaphore:
            await _restore_intent(intent_id)

    await asyncio.gather(*(one(intent_id) for intent_id in due))


def run_deferred_restore_job() -> None:
    """Entry point for APScheduler."""
    try:
        asyncio.run(_process_due())
    except Exception as exc:  # noqa: BLE001
        logger.error("deferred_restore_job_failed error=%s", exc, exc_info=True)
