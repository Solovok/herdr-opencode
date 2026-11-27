"""Background job that polls OpenCode runtimes for session updates."""

import asyncio
import logging
import time

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.core import LogicalSession, SessionStatus
from app.services.runtime_service import RuntimeService, RuntimeNotConfiguredError

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {
    SessionStatus.READY,
    SessionStatus.RUNNING,
    SessionStatus.WAITING_USER,
    SessionStatus.WAITING_PERMISSION,
    SessionStatus.PAUSED,
}

# Sessions that just timed out are skipped for a while.  Otherwise every job
# run waits for the same unreachable runtime and healthy sessions are delayed
# by several seconds.
_cooldown_until: dict[str, float] = {}


def _active_session_ids() -> list[str]:
    db = SessionLocal()
    try:
        rows = (
            db.query(LogicalSession.id)
            .filter(
                LogicalSession.runtime_session_id.isnot(None),
                LogicalSession.archived_at.is_(None),
                LogicalSession.status.in_(list(ACTIVE_STATUSES)),
            )
            .all()
        )
        return [row[0] for row in rows]
    finally:
        db.close()


def _is_cooling_down(session_id: str) -> bool:
    return _cooldown_until.get(session_id, 0) > time.monotonic()


def _cool_down(session_id: str) -> None:
    if _is_cooling_down(session_id):
        return
    _cooldown_until[session_id] = (
        time.monotonic() + settings.runtime_sync_cooldown_seconds
    )
    logger.warning(
        "runtime_sync_session_cooldown session=%s seconds=%s",
        session_id,
        settings.runtime_sync_cooldown_seconds,
    )


def _clear_cooldown(session_id: str) -> None:
    if _cooldown_until.pop(session_id, None) is not None:
        logger.info("runtime_sync_session_recovered session=%s", session_id)


async def _sync_one(session_id: str, semaphore: asyncio.Semaphore) -> None:
    """Sync one session in its own DB session and with a hard deadline.

    A slow or unreachable runtime must not delay updates for every other
    session, which happened when all sessions were synced sequentially in one
    shared DB session.
    """
    if _is_cooling_down(session_id):
        return

    async with semaphore:
        db = SessionLocal()
        service = RuntimeService(
            db,
            adapter_timeout=settings.runtime_sync_timeout_seconds,
        )
        try:
            session = (
                db.query(LogicalSession)
                .filter(LogicalSession.id == session_id)
                .first()
            )
            if session is None:
                return
            # The adapter has its own timeout; the outer deadline only guards
            # against a request that never returns at all.
            await asyncio.wait_for(
                service.sync_session(session),
                timeout=settings.runtime_sync_timeout_seconds + 2,
            )
            if service.last_sync_unreachable:
                _cool_down(session_id)
            else:
                _clear_cooldown(session_id)
        except asyncio.TimeoutError:
            db.rollback()
            _cool_down(session_id)
            logger.warning("runtime_sync_timeout session=%s", session_id)
        except RuntimeNotConfiguredError as exc:
            db.rollback()
            logger.warning(
                "runtime_sync_not_configured session=%s error=%s", session_id, exc
            )
        except Exception as exc:  # noqa: BLE001 - one bad runtime must not stop the job
            db.rollback()
            _cool_down(session_id)
            logger.error(
                "runtime_sync_session_failed session=%s error=%s",
                session_id,
                exc,
                exc_info=True,
            )
        finally:
            for adapter in service._adapters.values():
                try:
                    await adapter.close()
                except Exception:  # noqa: BLE001
                    pass
            db.close()


async def _sync_all() -> None:
    session_ids = _active_session_ids()
    if not session_ids:
        return

    semaphore = asyncio.Semaphore(max(1, settings.runtime_sync_concurrency))
    await asyncio.gather(
        *(_sync_one(session_id, semaphore) for session_id in session_ids)
    )


def run_runtime_sync_job() -> None:
    """Entry point for APScheduler."""
    try:
        asyncio.run(_sync_all())
    except Exception as exc:  # noqa: BLE001
        logger.error("runtime_sync_job_failed error=%s", exc, exc_info=True)
