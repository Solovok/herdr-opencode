"""Portable session snapshots and restore from history.

Snapshots are taken at archive time, stored outside the source machine and
contain the full OpenCode transcript plus git metadata.  Restore imports the
snapshot into a new runtime on any machine with the project and model, without
calling the original machine.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.core import (
    DeferredRestore,
    LogicalSession,
    Machine,
    SessionMessage,
    SessionSnapshot,
    SessionStatus,
)
from app.services.herdr_service import HerdrNotConfiguredError, HerdrService
from app.services.runtime_service import RuntimeNotConfiguredError, RuntimeService
from app.services.session_manager import SessionManager
from credentials.manager import CredentialManager

logger = get_logger(__name__)

SNAPSHOT_FORMAT_VERSION = 1


class SnapshotError(ValueError):
    """Snapshot/restore validation failed."""


class SnapshotService:
    def __init__(
        self,
        db: Session,
        runtime: Optional[RuntimeService] = None,
        herdr: Optional[HerdrService] = None,
    ):
        self.db = db
        self.runtime = runtime or RuntimeService(db)
        self.herdr = herdr or HerdrService(db)
        self.session_manager = SessionManager(db)
        self.credentials = CredentialManager()

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    async def _git_state(
        self, machine_id: str, working_dir: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        if not working_dir:
            return None
        try:
            return await self.herdr.git_status(machine_id, working_dir)
        except HerdrNotConfiguredError:
            # No helper: keep a text-only snapshot possible, but record that
            # git state could not be verified.
            logger.warning(
                "snapshot_git_state_unavailable", machine_id=machine_id
            )
            return None
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            if "Not a git repository" in text or "Path does not exist" in text:
                return None
            raise SnapshotError(
                f"Cannot verify git state on {machine_id}: {exc}"
            ) from exc

    async def create(
        self,
        session: LogicalSession,
        actor: str,
        *,
        adapter=None,
        allow_text_only: bool = False,
    ) -> SessionSnapshot:
        """Take a full snapshot at a safe point and store it.

        Full snapshots require a clean git tree.  ``allow_text_only`` is the
        explicit degraded fallback when the runtime cannot be exported.
        """
        if session.runtime_session_id:
            adapter = adapter or self.runtime._adapter_for_session(session)
            safe = await self.runtime.safe_point(session, adapter)
            if not safe["safe"]:
                raise SnapshotError(
                    "Session is not at a safe point: " + "; ".join(safe["reasons"])
                )

        git = await self._git_state(session.owner_machine_id, session.working_dir)
        if git and git.get("dirty"):
            changed = ", ".join(git.get("changed_files") or [])[:300]
            raise SnapshotError(
                "Working tree is dirty; commit or stash changes first"
                + (f": {changed}" if changed else "")
            )

        if session.runtime_session_id:
            try:
                exported = await adapter.export_session(session.runtime_session_id)
            except Exception as exc:  # noqa: BLE001
                if not allow_text_only:
                    raise SnapshotError(
                        f"Cannot export runtime transcript: {exc}"
                    ) from exc
                exported = None
            fidelity = "full"
        else:
            exported = None
            fidelity = "text_only"

        if exported is None:
            exported = self._text_export(session)
            fidelity = "text_only"

        redacted, vault_ref = self.credentials.redact_transcript(exported, session.id)
        info = redacted.get("info") or {}
        messages = redacted.get("messages") or []

        snapshot_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc)
        meta = {
            "snapshot_id": snapshot_id,
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "fidelity": fidelity,
            "source_machine_id": session.owner_machine_id,
            "source_runtime_session_id": session.runtime_session_id,
            "project_id": session.project_id,
            "working_dir": session.working_dir,
            "model_id": session.model_id,
            "provider_id": session.provider_id,
            "created_at": created_at.isoformat(),
            "git": git,
        }
        envelope = {
            "info": info,
            "messages": messages,
            "snapshot_meta": meta,
        }
        digest = None
        artifact_path = None
        size_bytes = 0
        if messages:
            raw = json.dumps(envelope, ensure_ascii=False, default=str).encode(
                "utf-8"
            )
            compressed = gzip.compress(raw, compresslevel=6)
            digest = hashlib.sha256(compressed).hexdigest()
            size_bytes = len(compressed)

            directory = Path(settings.snapshots_dir).expanduser() / session.id
            directory.mkdir(parents=True, exist_ok=True)
            artifact = directory / f"{snapshot_id}.json.gz"
            tmp = artifact.with_suffix(".tmp")
            tmp.write_bytes(compressed)
            os.replace(tmp, artifact)
            artifact_path = str(artifact)

        snapshot = SessionSnapshot(
            id=snapshot_id,
            logical_session_id=session.id,
            created_by=actor,
            source_machine_id=session.owner_machine_id,
            source_runtime_session_id=session.runtime_session_id,
            project_id=session.project_id,
            working_dir=session.working_dir,
            git_branch=(git or {}).get("branch"),
            git_commit=(git or {}).get("head"),
            git_dirty=bool((git or {}).get("dirty")),
            model_id=session.model_id,
            provider_id=session.provider_id,
            format_version=SNAPSHOT_FORMAT_VERSION,
            fidelity=fidelity,
            message_count=len(messages),
            size_bytes=size_bytes,
            sha256=digest,
            artifact_path=artifact_path,
            secrets_redacted=(vault_ref or {}).get("count", 0),
            vault_ref=vault_ref,
        )
        self.db.add(snapshot)
        self.db.flush()
        self.session_manager.record_event(
            session.id,
            "session.snapshot_created",
            {
                "session_id": session.id,
                "snapshot_id": snapshot_id,
                "fidelity": fidelity,
                "message_count": len(messages),
                "size_bytes": size_bytes,
                "git_commit": (git or {}).get("head"),
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.snapshot_created",
            actor,
            {
                "snapshot_id": snapshot_id,
                "fidelity": fidelity,
                "message_count": len(messages),
            },
        )
        self.db.commit()
        self.db.refresh(snapshot)

        # One current snapshot per session (no version history by design).
        keep = snapshot.id
        for old in (
            self.db.query(SessionSnapshot)
            .filter(
                SessionSnapshot.logical_session_id == session.id,
                SessionSnapshot.id != keep,
            )
            .all()
        ):
            try:
                if old.artifact_path:
                    Path(old.artifact_path).unlink(missing_ok=True)
            except OSError as exc:  # noqa: BLE001
                logger.warning(
                    "old_snapshot_remove_failed",
                    snapshot_id=old.id,
                    error=str(exc),
                )
            self.db.delete(old)
        self.db.commit()
        logger.info(
            "session_snapshot_created",
            session_id=session.id,
            snapshot_id=snapshot.id,
            fidelity=fidelity,
            message_count=snapshot.message_count,
        )
        return snapshot

    def _text_export(self, session: LogicalSession) -> Dict[str, Any]:
        created_ms = int(
            (session.created_at or datetime.now(timezone.utc)).timestamp() * 1000
        )
        model = {"providerID": session.provider_id, "id": session.model_id}
        tokens = {
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "cache": {"read": 0, "write": 0},
        }
        messages: list[dict[str, Any]] = []
        rows = (
            self.db.query(SessionMessage)
            .filter(SessionMessage.logical_session_id == session.id)
            .order_by(SessionMessage.id.asc())
            .all()
        )
        for row in rows:
            message_id = row.runtime_message_id or f"msg_{uuid.uuid4().hex[:24]}"
            if row.role == "user":
                messages.append(
                    {
                        "id": message_id,
                        "type": "user",
                        "text": row.text or "",
                        "time": {"created": created_ms},
                        "agents": [],
                        "files": [],
                    }
                )
            elif row.role == "assistant":
                messages.append(
                    {
                        "id": message_id,
                        "type": "assistant",
                        "content": [{"type": "text", "text": row.text or ""}],
                        "time": {"created": created_ms, "completed": created_ms},
                        "agent": "build",
                        "model": model,
                        "cost": 0,
                        "tokens": tokens,
                        "finish": "stop",
                        "rawFinish": "stop",
                        "snapshot": {},
                    }
                )
        return {
            "info": {
                "id": session.runtime_session_id or f"ses_{uuid.uuid4().hex[:24]}",
                "projectID": "",
                "title": session.project_id,
                "agent": "build",
                "model": model,
                "cost": 0,
                "tokens": tokens,
                "outcome": "succeeded",
                "location": {"directory": session.working_dir},
                "time": {"created": created_ms, "updated": created_ms},
            },
            "messages": messages,
        }

    async def archive(
        self,
        session: LogicalSession,
        actor: str,
        *,
        deferred_target_machine_id: Optional[str] = None,
        target_dir: Optional[str] = None,
        auto_restore: Optional[bool] = None,
    ) -> tuple[SessionSnapshot, Optional[DeferredRestore]]:
        """Snapshot, detach and optionally queue a restore for a target."""
        if session.archived_at is not None:
            raise SnapshotError("Session is already archived")

        if deferred_target_machine_id:
            machine = (
                self.db.query(Machine)
                .filter(Machine.id == deferred_target_machine_id)
                .first()
            )
            if machine is None:
                raise SnapshotError(
                    f"Target machine {deferred_target_machine_id} not found"
                )

        snapshot = await self.create(
            session,
            actor,
            allow_text_only=not session.runtime_session_id,
        )

        try:
            await self.herdr.close_session_pane(session)
        except Exception as exc:  # noqa: BLE001 - pane cleanup is best effort
            logger.warning(
                "archive_pane_close_failed",
                session_id=session.id,
                error=str(exc),
            )

        old_status = session.status
        old_runtime = session.runtime_session_id
        session.archived_at = datetime.now(timezone.utc)
        if session.status not in (
            SessionStatus.COMPLETED,
            SessionStatus.FAILED,
            SessionStatus.CANCELLED,
        ):
            session.status = SessionStatus.COMPLETED
            session.completed_at = datetime.now(timezone.utc)
        session.runtime_session_id = None
        session.runtime_last_message_id = None
        session.herdr_workspace_id = None
        session.herdr_pane_id = None
        session.herdr_machine_id = None

        intent = None
        if deferred_target_machine_id:
            intent = DeferredRestore(
                id=str(uuid.uuid4()),
                logical_session_id=session.id,
                snapshot_id=snapshot.id,
                target_machine_id=deferred_target_machine_id,
                target_dir=target_dir or snapshot.working_dir,
                state="pending",
                auto_restore=(
                    settings.deferred_restore_auto
                    if auto_restore is None
                    else auto_restore
                ),
                requested_by=actor,
                attempts=0,
                next_attempt_at=datetime.now(timezone.utc),
            )
            self.db.add(intent)
            self.session_manager.record_event(
                session.id,
                "session.deferred_restore_created",
                {
                    "session_id": session.id,
                    "intent_id": intent.id,
                    "snapshot_id": snapshot.id,
                    "target_machine_id": deferred_target_machine_id,
                    "target_dir": intent.target_dir,
                    "auto_restore": intent.auto_restore,
                },
            )

        self.session_manager.record_event(
            session.id,
            "session.archived",
            {
                "session_id": session.id,
                "status": old_status.value,
                "snapshot_id": snapshot.id,
                "old_runtime_session_id": old_runtime,
                "deferred_target_machine_id": deferred_target_machine_id,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.archived",
            actor,
            {
                "snapshot_id": snapshot.id,
                "old_runtime_session_id": old_runtime,
                "deferred_target_machine_id": deferred_target_machine_id,
            },
        )
        self.db.commit()
        self.db.refresh(session)
        if intent is not None:
            self.db.refresh(intent)
        logger.info(
            "session_archived",
            session_id=session.id,
            snapshot_id=snapshot.id,
            deferred_target=deferred_target_machine_id,
        )
        return snapshot, intent

    # ------------------------------------------------------------------
    # Restore
    # ------------------------------------------------------------------

    def latest_snapshot(self, session_id: str) -> Optional[SessionSnapshot]:
        return (
            self.db.query(SessionSnapshot)
            .filter(SessionSnapshot.logical_session_id == session_id)
            .order_by(SessionSnapshot.created_at.desc())
            .first()
        )

    async def _validate_target(
        self,
        session: LogicalSession,
        snapshot: SessionSnapshot,
        target_machine_id: str,
        target_dir: str,
        target_adapter,
    ) -> Dict[str, Any]:
        # Helper must be reachable for pane + git validation.
        try:
            await self.herdr.get_client(target_machine_id).panes()
        except HerdrNotConfiguredError as exc:
            raise SnapshotError(
                f"Herdr helper is not configured on {target_machine_id}"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise SnapshotError(
                f"Herdr helper on {target_machine_id} is unreachable: {exc}"
            ) from exc

        target_git = await self._git_state(target_machine_id, target_dir)
        if target_git and target_git.get("dirty"):
            changed = ", ".join(target_git.get("changed_files") or [])[:300]
            raise SnapshotError(
                f"Working tree on {target_machine_id} is dirty; commit or stash first"
                + (f": {changed}" if changed else "")
            )
        if snapshot.git_commit and target_git:
            if target_git.get("head") != snapshot.git_commit:
                raise SnapshotError(
                    f"Target repository is at {target_git.get('head')}, snapshot "
                    f"expects {snapshot.git_commit}. Checkout the required commit first."
                )
        elif snapshot.git_commit and not target_git:
            raise SnapshotError(
                f"Working directory on {target_machine_id} is not a git repository"
            )

        if session.model_id and snapshot.model_id:
            try:
                models = await target_adapter.list_model_details()
            except Exception as exc:  # noqa: BLE001
                raise SnapshotError(
                    f"Cannot inspect models on {target_machine_id}: {exc}"
                ) from exc
            available = [
                model
                for model in models
                if model.get("enabled") is not False
                and model.get("status") != "deprecated"
            ]
            if not any(
                model.get("id") == snapshot.model_id
                and (
                    not snapshot.provider_id
                    or model.get("providerID") == snapshot.provider_id
                )
                for model in available
            ):
                raise SnapshotError(
                    f"Model {snapshot.provider_id or ''}/{snapshot.model_id} "
                    f"is not available on {target_machine_id}"
                )
        return target_git or {}

    async def _prepare_payload(
        self, payload: Dict[str, Any], target_dir: str, adapter
    ) -> Dict[str, Any]:
        """Normalize imported info/messages for a target OpenCode instance."""
        info = payload.setdefault("info", {})
        project_id = None
        try:
            project_id = await adapter.resolve_project_id(target_dir)
        except Exception:  # noqa: BLE001 - older runtime without project API
            project_id = None
        if project_id:
            info["projectID"] = project_id
        elif not info.get("projectID"):
            info["projectID"] = hashlib.sha1(
                target_dir.encode("utf-8")
            ).hexdigest()
        info["location"] = {"directory": target_dir}
        info.setdefault("agent", "build")
        info.setdefault("cost", 0)
        info.setdefault(
            "tokens",
            {
                "input": 0,
                "output": 0,
                "reasoning": 0,
                "cache": {"read": 0, "write": 0},
            },
        )
        info.setdefault("outcome", "succeeded")

        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        model = info.get("model") or {}
        tokens = info.get("tokens") or {}
        for message in payload.get("messages") or []:
            message_type = message.get("type")
            if message_type == "user":
                message.setdefault("time", {"created": now_ms})
                message.setdefault("agents", [])
                message.setdefault("files", [])
            elif message_type == "assistant":
                message.setdefault(
                    "time", {"created": now_ms, "completed": now_ms}
                )
                message.setdefault("agent", "build")
                message.setdefault("model", model)
                message.setdefault("cost", 0)
                message.setdefault("tokens", tokens)
                message.setdefault("finish", "stop")
                message.setdefault("rawFinish", "stop")
                message.setdefault("snapshot", {})
        return payload

    async def restore(
        self,
        session: LogicalSession,
        target_machine_id: str,
        actor: str,
        *,
        snapshot_id: Optional[str] = None,
        target_dir: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> LogicalSession:
        if request_id and self.session_manager.has_event(
            session.id, "session.restored", request_id
        ):
            return session

        snapshot = (
            self.db.query(SessionSnapshot)
            .filter(SessionSnapshot.id == snapshot_id)
            .first()
            if snapshot_id
            else self.latest_snapshot(session.id)
        )
        if snapshot is None:
            raise SnapshotError("No snapshot available for this session")

        target_dir = target_dir or snapshot.working_dir or session.working_dir
        if not target_dir:
            raise SnapshotError("Snapshot has no working directory")

        target_adapter = self.runtime.get_adapter(target_machine_id)
        await self._validate_target(
            session, snapshot, target_machine_id, target_dir, target_adapter
        )

        if not snapshot.artifact_path:
            raise SnapshotError("Snapshot contains no messages to import")
        raw = gzip.decompress(Path(snapshot.artifact_path).read_bytes())
        payload = json.loads(raw.decode("utf-8"))
        try:
            payload = self.credentials.resolve_transcript(
                payload, snapshot.vault_ref
            )
        except Exception as exc:  # noqa: BLE001
            raise SnapshotError(
                f"Snapshot secret vault entries are missing: {exc}"
            ) from exc

        payload = await self._prepare_payload(payload, target_dir, target_adapter)
        info = payload.get("info") or {}
        messages = payload.get("messages") or []
        if not info:
            raise SnapshotError("Snapshot does not contain session info")
        # The import endpoint rewrites the runtime ID and message IDs itself.
        new_runtime_id = await target_adapter.import_session(payload, target_dir)

        old_owner = session.owner_machine_id
        old_runtime = session.runtime_session_id
        session.owner_machine_id = target_machine_id
        session.lease_epoch += 1
        session.generation = (session.generation or 1) + 1
        session.runtime_session_id = new_runtime_id
        session.runtime_last_message_id = None
        session.working_dir = target_dir
        session.status = SessionStatus.READY
        session.completed_at = None
        session.archived_at = None
        session.herdr_workspace_id = None
        session.herdr_pane_id = None
        session.herdr_machine_id = None
        session.restored_from_snapshot_id = snapshot.id
        self.session_manager.record_event(
            session.id,
            "session.restored",
            {
                "session_id": session.id,
                "snapshot_id": snapshot.id,
                "from_machine": old_owner,
                "to_machine": target_machine_id,
                "old_runtime_session_id": old_runtime,
                "new_runtime_session_id": new_runtime_id,
                "generation": session.generation,
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.restored",
            actor,
            {
                "snapshot_id": snapshot.id,
                "from_machine": old_owner,
                "to_machine": target_machine_id,
                "request_id": request_id,
            },
        )
        self.db.commit()

        try:
            await self.herdr.open_session_pane(session)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "snapshot_restore_pane_failed",
                session_id=session.id,
                machine_id=target_machine_id,
                error=str(exc),
            )
            self.session_manager.record_event(
                session.id,
                "session.herdr_open_failed",
                {"error": str(exc), "machine_id": target_machine_id},
            )
            self.db.commit()
        self.db.refresh(session)
        logger.info(
            "session_restored",
            session_id=session.id,
            snapshot_id=snapshot.id,
            machine_id=target_machine_id,
            generation=session.generation,
        )
        return session
