"""Import existing OpenCode panes from Herdr into logical sessions."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.core import LogicalSession, Machine, Project, SessionStatus
from app.services.herdr_service import HerdrService, HerdrNotConfiguredError
from app.services.runtime_service import RuntimeService, RuntimeNotConfiguredError
from app.services.session_manager import SessionManager

logger = get_logger(__name__)


def _norm(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("…", "").strip()).lower()


def _slug(path: str) -> str:
    name = Path(path).name.lower()
    slug = re.sub(r"[^a-z0-9_-]+", "-", name).strip("-") or "imported"
    return slug[:48]


async def import_panes(db: Session) -> list[dict[str, Any]]:
    imported: list[dict[str, Any]] = []
    herdr = HerdrService(db)
    runtime = RuntimeService(db)

    for machine in db.query(Machine).all():
        if not machine.helper_configured or not machine.runtime_configured:
            continue
        try:
            panes = (await herdr.panes(machine.id)).get("panes", [])
            adapter = runtime.get_adapter(machine.id)
            sessions = await adapter.list_sessions(limit=200)
        except (HerdrNotConfiguredError, RuntimeNotConfiguredError, Exception) as exc:
            logger.warning("pane_import_machine_failed", machine_id=machine.id, error=str(exc))
            continue

        for pane in panes:
            if pane.get("agent") != "opencode" or not pane.get("pane_id"):
                continue
            if (
                db.query(LogicalSession)
                .filter(
                    LogicalSession.herdr_pane_id == pane["pane_id"],
                    LogicalSession.herdr_machine_id == machine.id,
                )
                .first()
            ):
                continue

            title = re.sub(r"^OC\s*\|\s*", "", pane.get("title") or "")
            wanted = _norm(title)
            candidates = []
            for session in sessions:
                candidate = _norm(session.get("title"))
                if not candidate:
                    continue
                if candidate.startswith(wanted[:24]) or wanted.startswith(candidate[:24]):
                    candidates.append(session)
            if not candidates:
                continue
            # Most recently updated is the best guess for the live TUI.
            candidates.sort(
                key=lambda s: (s.get("time") or {}).get("updated", 0), reverse=True
            )
            runtime_session_id = candidates[0].get("id")
            if not runtime_session_id:
                continue
            if (
                db.query(LogicalSession)
                .filter(LogicalSession.runtime_session_id == runtime_session_id)
                .first()
            ):
                continue

            try:
                detail = await adapter.get_session(runtime_session_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "pane_import_session_detail_failed",
                    machine_id=machine.id,
                    session_id=runtime_session_id,
                    error=str(exc),
                )
                continue

            location = detail.get("location") or {}
            working_dir = location.get("directory") or pane.get("cwd")
            if not working_dir:
                continue
            project = (
                db.query(Project).filter(Project.working_dir == working_dir).first()
            )
            if not project:
                project_id = _slug(working_dir)
                base_id = project_id
                n = 1
                while db.query(Project).filter(Project.id == project_id).first():
                    n += 1
                    project_id = f"{base_id}-{n}"
                project = Project(
                    id=project_id,
                    name=Path(working_dir).name or project_id,
                    repo_url=f"file://{working_dir}",
                    default_branch="main",
                    working_dir=working_dir,
                )
                db.add(project)
                db.flush()

            model = detail.get("model") or {}
            session_id = f"sess-import-{uuid.uuid4().hex[:12]}"
            logical = LogicalSession(
                id=session_id,
                project_id=project.id,
                status=SessionStatus.READY,
                owner_machine_id=machine.id,
                lease_epoch=0,
                runtime_type="opencode",
                runtime_session_id=runtime_session_id,
                working_dir=working_dir,
                provider_id=model.get("providerID"),
                model_id=model.get("id"),
                herdr_workspace_id=pane.get("workspace_id"),
                herdr_pane_id=pane.get("pane_id"),
                herdr_machine_id=machine.id,
            )
            db.add(logical)
            db.commit()
            db.refresh(logical)
            manager = SessionManager(db)
            manager.record_event(
                logical.id,
                "session.imported",
                {
                    "session_id": logical.id,
                    "runtime_session_id": runtime_session_id,
                    "pane_id": logical.herdr_pane_id,
                    "machine_id": machine.id,
                },
            )
            manager.record_audit(
                logical.id,
                "session.imported",
                "herdr-import",
                {"pane_id": logical.herdr_pane_id, "machine_id": machine.id},
            )
            db.commit()
            imported.append(
                {
                    "id": logical.id,
                    "project_id": logical.project_id,
                    "machine_id": logical.owner_machine_id,
                    "runtime_session_id": logical.runtime_session_id,
                    "working_dir": logical.working_dir,
                    "provider_id": logical.provider_id,
                    "model_id": logical.model_id,
                    "herdr_pane_id": logical.herdr_pane_id,
                    "title": title or runtime_session_id,
                }
            )
            logger.info(
                "pane_imported",
                session_id=logical.id,
                machine_id=machine.id,
                pane_id=logical.herdr_pane_id,
                runtime_session_id=runtime_session_id,
            )
    return imported
