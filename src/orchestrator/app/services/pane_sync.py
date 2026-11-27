"""Follow the OpenCode session that is actually active in each Herdr pane.

The OpenCode TUI shows the current session title in the terminal title
(``OC | <title>``).  When the user switches sessions with ctrl+p the title
changes, so a periodic reconciliation can detect the new runtime session and
emit ``session.pane_switched`` for the Telegram gateway.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.core import LogicalSession, Machine, Project, SessionStatus
from app.services.runtime_service import RuntimeNotConfiguredError, RuntimeService
from app.services.herdr_service import HerdrNotConfiguredError, HerdrService
from app.services.session_manager import SessionManager

logger = get_logger(__name__)

_OC_PREFIX = re.compile(r"^OC\s*\|\s*", re.IGNORECASE)
_ELLIPSIS = re.compile(r"(?:…|\.\.\.)\s*$")
# Require the same title on two consecutive polls before switching.  The TUI
# redraw can briefly expose a stale title while the user is in the picker.
_SWITCH_CONFIRMATIONS = 2
_pending: dict[str, tuple[str, int]] = {}


def _norm_title(value: Optional[str]) -> str:
    value = _OC_PREFIX.sub("", (value or "").strip())
    value = _ELLIPSIS.sub("", value)
    return re.sub(r"\s+", " ", value).strip().lower()


def _is_truncated(value: Optional[str]) -> bool:
    return bool(re.search(r"(?:…|\.\.\.)\s*$", (value or "").strip()))


def _directory(value: Any) -> Optional[str]:
    return str(value).rstrip("/") or "/" if value else None


def _session_directory(session: dict) -> Optional[str]:
    location = session.get("location") or {}
    return location.get("directory") or session.get("directory")


def _session_updated(session: dict) -> int:
    time = session.get("time") or {}
    return int(time.get("updated") or time.get("created") or 0)


def match_runtime_session(
    pane: dict, sessions: list[dict], current_runtime_id: Optional[str] = None
) -> Optional[dict]:
    """Return the OpenCode session that matches a pane title.

    Ambiguous matches are ignored unless the currently bound session is one
    of the candidates, which prevents the topic from flipping between two
    sessions with generic titles.
    """
    title = _norm_title(pane.get("title"))
    if not title:
        return None
    truncated = _is_truncated(pane.get("title"))
    cwd = _directory(pane.get("cwd"))

    candidates: list[dict] = []
    for session in sessions:
        session_id = session.get("id")
        if not session_id:
            continue
        if session.get("parentID") or session.get("parent_id"):
            continue
        directory = _directory(_session_directory(session))
        if cwd and directory and directory != cwd:
            continue
        session_title = _norm_title(session.get("title"))
        if not session_title:
            continue
        if truncated:
            matches = session_title.startswith(title)
        else:
            matches = session_title == title
        if matches:
            candidates.append(session)

    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    if current_runtime_id:
        for session in candidates:
            if session.get("id") == current_runtime_id:
                return session
    # Several sessions share the same (often generated) title: stay put.
    return None


class PaneSyncService:
    """Reconcile logical sessions with the OpenCode sessions shown in panes."""

    def __init__(
        self,
        db: Session,
        herdr: Optional[HerdrService] = None,
        runtime: Optional[RuntimeService] = None,
    ):
        self.db = db
        self.herdr = herdr or HerdrService(db)
        self.runtime = runtime or RuntimeService(db)
        self.session_manager = SessionManager(db)

    async def sync(self) -> list[dict[str, Any]]:
        changed: list[dict[str, Any]] = []
        machines = [
            machine
            for machine in self.db.query(Machine).all()
            if machine.helper_configured and machine.runtime_configured
        ]
        for machine in machines:
            try:
                panes = (await self.herdr.panes(machine.id)).get("panes", [])
                adapter = self.runtime.get_adapter(machine.id)
                sessions = await adapter.list_sessions(limit=500)
            except (
                HerdrNotConfiguredError,
                RuntimeNotConfiguredError,
                Exception,
            ) as exc:  # noqa: BLE001 - one bad machine must not stop the job
                logger.warning(
                    "pane_sync_machine_failed",
                    machine_id=machine.id,
                    error=str(exc),
                )
                continue

            for pane in panes:
                pane_id = pane.get("pane_id")
                if pane.get("agent") != "opencode" or not pane_id:
                    continue
                try:
                    item = await self._sync_pane(machine, pane, sessions, adapter)
                except Exception as exc:  # noqa: BLE001
                    self.db.rollback()
                    logger.error(
                        "pane_sync_failed",
                        machine_id=machine.id,
                        pane_id=pane_id,
                        error=str(exc),
                        exc_info=True,
                    )
                    continue
                if item:
                    changed.append(item)

            changed.extend(self._clear_stale_panes(machine, panes))
        return changed

    def _clear_stale_panes(
        self, machine: Machine, panes: list[dict]
    ) -> list[dict[str, Any]]:
        """Detach sessions whose Herdr pane no longer exists."""
        pane_ids = {p.get("pane_id") for p in panes if p.get("pane_id")}
        stale = (
            self.db.query(LogicalSession)
            .filter(
                LogicalSession.herdr_pane_id.isnot(None),
                LogicalSession.herdr_machine_id == machine.id,
            )
            .all()
        )
        changed: list[dict[str, Any]] = []
        for session in stale:
            pane_id = session.herdr_pane_id
            if pane_id in pane_ids:
                continue
            session.herdr_pane_id = None
            session.herdr_workspace_id = None
            session.herdr_machine_id = None
            payload = {
                "session_id": session.id,
                "pane_id": pane_id,
                "machine_id": machine.id,
            }
            self.session_manager.record_event(
                session.id, "session.pane_closed", payload
            )
            self.db.commit()
            changed.append(payload)
            logger.info(
                "pane_closed",
                machine_id=machine.id,
                pane_id=pane_id,
                session_id=session.id,
            )
        return changed

    async def _sync_pane(
        self, machine: Machine, pane: dict, sessions: list[dict], adapter
    ) -> Optional[dict[str, Any]]:
        pane_id = pane["pane_id"]
        pending_key = f"{machine.id}:{pane_id}"
        current = (
            self.db.query(LogicalSession)
            .filter(
                LogicalSession.herdr_pane_id == pane_id,
                LogicalSession.herdr_machine_id == machine.id,
            )
            .first()
        )
        current_runtime_id = current.runtime_session_id if current else None
        match = match_runtime_session(pane, sessions, current_runtime_id)
        if not match:
            _pending.pop(pending_key, None)
            return None

        runtime_id = str(match["id"])
        if current and current.runtime_session_id == runtime_id:
            _pending.pop(pending_key, None)
            return None

        previous = _pending.get(pending_key)
        count = previous[1] + 1 if previous and previous[0] == runtime_id else 1
        if count < _SWITCH_CONFIRMATIONS:
            _pending[pending_key] = (runtime_id, count)
            return None
        _pending.pop(pending_key, None)

        target = (
            self.db.query(LogicalSession)
            .filter(
                LogicalSession.runtime_session_id == runtime_id,
                LogicalSession.owner_machine_id == machine.id,
            )
            .first()
        )
        if (current and current.archived_at is not None) or (
            target and target.archived_at is not None
        ):
            logger.info(
                "pane_sync_archived_skipped",
                machine_id=machine.id,
                pane_id=pane_id,
                runtime_session_id=runtime_id,
            )
            return None
        if target and target.herdr_pane_id and target.herdr_pane_id != pane_id:
            logger.warning(
                "pane_sync_session_already_has_pane",
                machine_id=machine.id,
                pane_id=pane_id,
                runtime_session_id=runtime_id,
                other_pane=target.herdr_pane_id,
            )
            return None

        old_session_id = current.id if current else None
        if target is None:
            target = await self._import_session(machine, pane, match, adapter)

        if current and current.id != target.id:
            current.herdr_pane_id = None
            current.herdr_workspace_id = None
            current.herdr_machine_id = None

        target.herdr_pane_id = pane_id
        target.herdr_workspace_id = pane.get("workspace_id")
        target.herdr_machine_id = machine.id
        self.db.flush()

        payload = {
            "session_id": target.id,
            "old_session_id": old_session_id,
            "new_session_id": target.id,
            "runtime_session_id": runtime_id,
            "pane_id": pane_id,
            "workspace_id": pane.get("workspace_id"),
            "machine_id": machine.id,
            "project_id": target.project_id,
            "session_title": match.get("title") or pane.get("title"),
        }
        self.session_manager.record_event(target.id, "session.pane_switched", payload)
        self.db.commit()
        self.db.refresh(target)
        logger.info(
            "pane_session_switched",
            machine_id=machine.id,
            pane_id=pane_id,
            old_session_id=old_session_id,
            new_session_id=target.id,
            runtime_session_id=runtime_id,
        )
        return payload

    async def _import_session(
        self, machine: Machine, pane: dict, session: dict, adapter
    ) -> LogicalSession:
        runtime_id = str(session["id"])
        try:
            detail = await adapter.get_session(runtime_id)
        except Exception:
            detail = session

        location = detail.get("location") or {}
        working_dir = location.get("directory") or pane.get("cwd")
        if not working_dir:
            raise ValueError(f"Session {runtime_id} has no working directory")

        project = (
            self.db.query(Project)
            .filter(Project.working_dir == working_dir)
            .first()
        )
        if project is None:
            project_id = self._project_id(working_dir)
            project = Project(
                id=project_id,
                name=Path(working_dir).name or project_id,
                repo_url=f"file://{working_dir}",
                default_branch="main",
                working_dir=working_dir,
            )
            self.db.add(project)
            self.db.flush()

        model = detail.get("model") or {}
        logical = LogicalSession(
            id=f"sess-import-{uuid.uuid4().hex[:12]}",
            project_id=project.id,
            status=SessionStatus.READY,
            owner_machine_id=machine.id,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id=runtime_id,
            working_dir=working_dir,
            provider_id=model.get("providerID"),
            model_id=model.get("id"),
            herdr_workspace_id=pane.get("workspace_id"),
            herdr_pane_id=pane.get("pane_id"),
            herdr_machine_id=machine.id,
        )
        self.db.add(logical)
        self.db.flush()
        self.session_manager.record_event(
            logical.id,
            "session.imported",
            {
                "session_id": logical.id,
                "runtime_session_id": runtime_id,
                "pane_id": logical.herdr_pane_id,
                "machine_id": machine.id,
            },
        )
        self.session_manager.record_audit(
            logical.id,
            "session.imported",
            "pane-sync",
            {"pane_id": logical.herdr_pane_id, "machine_id": machine.id},
        )
        self.db.commit()
        self.db.refresh(logical)
        logger.info(
            "pane_session_imported",
            session_id=logical.id,
            machine_id=machine.id,
            pane_id=logical.herdr_pane_id,
            runtime_session_id=runtime_id,
        )
        return logical

    def _project_id(self, working_dir: str) -> str:
        slug = re.sub(
            r"[^a-z0-9_-]+", "-", Path(working_dir).name.lower()
        ).strip("-") or "imported"
        slug = slug[:48]
        base = slug
        index = 1
        while self.db.query(Project).filter(Project.id == slug).first():
            index += 1
            slug = f"{base}-{index}"
        return slug
