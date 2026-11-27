"""Restore OpenCode inside existing Herdr panes after a reboot.

Herdr restores the pane layout, but panes come back as plain shells: the
OpenCode TUI inside them is not restarted.  The orchestrator already knows the
runtime session id and the pane binding, so it can start the correct session
again without the user hunting through ``ctrl+p``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.core import LogicalSession, Machine, SessionStatus
from app.services.herdr_service import HerdrNotConfiguredError, HerdrService
from app.services.session_manager import SessionManager

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {
    SessionStatus.READY,
    SessionStatus.RUNNING,
    SessionStatus.WAITING_USER,
    SessionStatus.WAITING_PERMISSION,
    SessionStatus.PAUSED,
}

_retry_after: dict[str, float] = {}


def _cool_down(session_id: str) -> None:
    _retry_after[session_id] = time.monotonic() + settings.session_recover_retry_seconds


def _is_cooling_down(session_id: str) -> bool:
    return _retry_after.get(session_id, 0) > time.monotonic()


def _active_sessions(db) -> list[LogicalSession]:
    return (
        db.query(LogicalSession)
        .filter(
            LogicalSession.runtime_session_id.isnot(None),
            LogicalSession.archived_at.is_(None),
            LogicalSession.herdr_pane_id.isnot(None),
            LogicalSession.status.in_(list(ACTIVE_STATUSES)),
        )
        .all()
    )


async def _recover_machine(db, machine: Machine, herdr: HerdrService) -> int:
    try:
        panes = (await herdr.panes(machine.id)).get("panes", [])
    except (HerdrNotConfiguredError, Exception) as exc:  # noqa: BLE001
        logger.debug(
            "session_recover_machine_unavailable",
            machine_id=machine.id,
            error=str(exc),
        )
        return 0

    by_pane = {pane.get("pane_id"): pane for pane in panes if pane.get("pane_id")}
    by_workspace = {
        pane.get("workspace_id"): pane
        for pane in panes
        if pane.get("workspace_id") and not pane.get("agent")
    }
    sessions = [
        session
        for session in _active_sessions(db)
        if (session.herdr_machine_id or session.owner_machine_id) == machine.id
        and session.owner_machine_id == machine.id
    ]
    recovered = 0
    for session in sessions:
        if _is_cooling_down(session.id):
            continue

        pane = by_pane.get(session.herdr_pane_id)
        if pane is None and session.herdr_workspace_id:
            pane = by_workspace.get(session.herdr_workspace_id)
            if pane is not None:
                session.herdr_pane_id = pane.get("pane_id")
                session.herdr_machine_id = machine.id
                db.commit()

        if pane is None:
            logger.debug(
                "session_recover_pane_missing",
                session_id=session.id,
                machine_id=machine.id,
                pane_id=session.herdr_pane_id,
            )
            _cool_down(session.id)
            continue

        if (
            pane.get("agent") == "opencode"
            and pane.get("agent_session_id") == session.runtime_session_id
        ):
            continue
        # The TUI may still be starting: Herdr detects it a moment later.
        # Do not launch a second OpenCode process into that pane.
        if not pane.get("agent") and str(pane.get("title") or "").startswith("OC |"):
            _cool_down(session.id)
            continue
        if pane.get("agent"):
            logger.info(
                "session_recover_pane_busy",
                session_id=session.id,
                machine_id=machine.id,
                pane_id=session.herdr_pane_id,
                agent=pane.get("agent"),
                agent_session_id=pane.get("agent_session_id"),
            )
            _cool_down(session.id)
            continue

        try:
            result = await herdr.start_agent(
                machine.id,
                session.herdr_pane_id,
                session.runtime_session_id,
                session.working_dir or "/",
            )
        except Exception as exc:  # noqa: BLE001
            _cool_down(session.id)
            logger.warning(
                "session_recover_start_failed",
                session_id=session.id,
                machine_id=machine.id,
                pane_id=session.herdr_pane_id,
                error=str(exc),
            )
            continue

        status = result.get("status")
        if status in ("started", "already_running"):
            _retry_after.pop(session.id, None)
            session.herdr_workspace_id = pane.get("workspace_id")
            session.herdr_machine_id = machine.id
            session.last_heartbeat_at = datetime.now(timezone.utc)
            db.commit()
            SessionManager(db).record_event(
                session.id,
                "session.pane_recovered",
                {
                    "session_id": session.id,
                    "machine_id": machine.id,
                    "pane_id": session.herdr_pane_id,
                    "runtime_session_id": session.runtime_session_id,
                    "status": status,
                },
            )
            db.commit()
            recovered += 1
            logger.info(
                "session_pane_recovered",
                session_id=session.id,
                machine_id=machine.id,
                pane_id=session.herdr_pane_id,
                status=status,
            )
        else:
            _cool_down(session.id)
            logger.info(
                "session_recover_skipped",
                session_id=session.id,
                machine_id=machine.id,
                pane_id=session.herdr_pane_id,
                status=status,
            )
    return recovered


async def _recover_all() -> None:
    db = SessionLocal()
    herdr = HerdrService(db)
    try:
        machines = [
            machine
            for machine in db.query(Machine).all()
            if machine.helper_configured and machine.runtime_configured
        ]
        for machine in machines:
            try:
                await _recover_machine(db, machine, herdr)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                logger.error(
                    "session_recover_machine_failed",
                    machine_id=machine.id,
                    error=str(exc),
                    exc_info=True,
                )
    finally:
        db.close()


def run_session_recover_job() -> None:
    """Entry point for APScheduler."""
    try:
        asyncio.run(_recover_all())
    except Exception as exc:  # noqa: BLE001
        logger.error("session_recover_job_failed error=%s", exc, exc_info=True)
