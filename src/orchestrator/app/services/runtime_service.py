"""Runtime control for logical sessions.

The orchestrator is the control plane; the actual agent process lives in the
OpenCode HTTP server on the owner machine. This service translates logical
session operations into OpenCode API calls and keeps the local message and
permission log in sync.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

from sqlalchemy import and_
from sqlalchemy.orm import Session

import sys
from pathlib import Path

src_dir = Path(__file__).parent.parent.parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from adapters.base import AdapterError, ConnectionError, SessionNotFoundError
from adapters.opencode_adapter import OpenCodeAdapter
from credentials.manager import CredentialManager

from app.core.logging import get_logger
from app.core.config import settings
from app.models.core import (
    LogicalSession,
    Machine,
    PermissionRequest,
    SessionMessage,
    SessionStatus,
)
from app.services.session_manager import SessionManager
from app.services.herdr_service import HerdrService, HerdrNotConfiguredError

logger = get_logger(__name__)

PERMISSION_TTL = timedelta(minutes=15)

# Interactive restore/transfer preflight: a closed machine must fail in a few
# seconds instead of blocking the Telegram handler for the adapter's 30s.
PREFLIGHT_TIMEOUT = 5.0


class RuntimeNotConfiguredError(Exception):
    """Machine has no runtime endpoint or credential."""


class TargetUnavailableError(ValueError):
    """The target machine/helper is temporarily unreachable."""

    def __init__(self, machine_id: str, message: str):
        super().__init__(message)
        self.machine_id = machine_id


class RuntimeService:
    """Runtime operations for logical sessions."""

    def __init__(self, db: Session, adapter_timeout: float = 30.0):
        self.db = db
        self.adapter_timeout = adapter_timeout
        # Set by sync_session() when the runtime itself is unreachable, so the
        # background job can back off from that machine instead of retrying
        # every few seconds.
        self.last_sync_unreachable = False
        self.session_manager = SessionManager(db)
        self.credentials = CredentialManager()
        self.herdr = HerdrService(db)
        self._adapters: Dict[str, OpenCodeAdapter] = {}

    async def _ensure_dir(self, machine_id: str, path: Optional[str]) -> None:
        if not path:
            return
        try:
            await self.herdr.ensure_dir(machine_id, path)
        except HerdrNotConfiguredError:
            # Local/desktop and tests can still create the directory directly.
            try:
                os.makedirs(path, exist_ok=True)
            except OSError as exc:
                logger.warning(
                    "working_dir_create_failed", machine_id=machine_id, path=path, error=str(exc)
                )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Cannot create working directory {path} on {machine_id}: {exc}") from exc

    # ------------------------------------------------------------------
    # Adapter lifecycle
    # ------------------------------------------------------------------

    def get_adapter(self, machine_id: str) -> OpenCodeAdapter:
        if machine_id in self._adapters:
            return self._adapters[machine_id]

        machine = self.db.query(Machine).filter(Machine.id == machine_id).first()
        if not machine:
            raise RuntimeNotConfiguredError(f"Machine {machine_id} not found")
        if not machine.runtime_api_url or not machine.runtime_credential_key:
            raise RuntimeNotConfiguredError(
                f"Machine {machine_id} has no runtime endpoint configured"
            )

        password = self.credentials.get(
            machine.runtime_credential_type or "encrypted_file",
            machine.runtime_credential_key,
        )
        if not password:
            raise RuntimeNotConfiguredError(
                f"Runtime credential for machine {machine_id} is missing"
            )

        adapter = OpenCodeAdapter(
            base_url=machine.runtime_api_url,
            password=password,
            version=str((machine.capabilities or {}).get("opencode_version", "unknown")),
            timeout=self.adapter_timeout,
        )
        self._adapters[machine_id] = adapter
        return adapter

    def configure_machine(
        self,
        machine_id: str,
        api_url: str,
        password: Optional[str] = None,
        credential_type: Optional[str] = None,
    ) -> Machine:
        machine = self.db.query(Machine).filter(Machine.id == machine_id).first()
        if not machine:
            raise ValueError(f"Machine {machine_id} not found")

        machine.runtime_api_url = api_url
        if password:
            stored = self.credentials.store(
                f"machine:{machine_id}:runtime",
                password,
                storage_type="encrypted_file",
            )
            machine.runtime_credential_type = stored["storage_type"]
            machine.runtime_credential_key = stored["storage_key"]
        elif credential_type:
            machine.runtime_credential_type = credential_type

        self.db.commit()
        self.db.refresh(machine)
        self._adapters.pop(machine_id, None)
        logger.info(
            "machine_runtime_configured",
            machine_id=machine_id,
            api_url=api_url,
            has_password=bool(password),
        )
        return machine

    def configure_helper(
        self, machine_id: str, api_url: str, token: Optional[str] = None
    ) -> Machine:
        machine = self.db.query(Machine).filter(Machine.id == machine_id).first()
        if not machine:
            raise ValueError(f"Machine {machine_id} not found")
        machine.helper_api_url = api_url
        if token:
            stored = self.credentials.store(
                f"machine:{machine_id}:helper",
                token,
                storage_type="encrypted_file",
            )
            machine.helper_credential_type = stored["storage_type"]
            machine.helper_credential_key = stored["storage_key"]
        self.db.commit()
        self.db.refresh(machine)
        return machine

    async def validate_machine(self, machine_id: str) -> Dict[str, Any]:
        try:
            adapter = self.get_adapter(machine_id)
            info = await adapter.get_info()
            return {
                "configured": True,
                "reachable": True,
                "version": (info or {}).get("version"),
                "error": None,
            }
        except (RuntimeNotConfiguredError, AdapterError, ConnectionError) as exc:
            return {
                "configured": False,
                "reachable": False,
                "version": None,
                "error": str(exc),
            }

    def _adapter_for_session(self, session: LogicalSession) -> OpenCodeAdapter:
        if not session.runtime_session_id:
            raise RuntimeNotConfiguredError(
                f"Session {session.id} has no runtime session"
            )
        return self.get_adapter(session.owner_machine_id)

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def start_runtime(
        self,
        session: LogicalSession,
        initial_prompt: Optional[str] = None,
    ) -> LogicalSession:
        adapter = self.get_adapter(session.owner_machine_id)
        working_dir = session.working_dir or "."
        await self._ensure_dir(session.owner_machine_id, working_dir)
        model = session.model_id
        provider = session.provider_id

        from adapters.base import BackendType, SessionConfig

        config = SessionConfig(
            project_dir=working_dir,
            backend_type=BackendType.API
            if session.runtime_type != "claude_code_cli"
            else BackendType.SUBSCRIPTION_CLI,
            provider=provider or "",
            model=model or "",
        )
        runtime_session_id = await adapter.start_session(config)

        session.runtime_session_id = runtime_session_id
        session.status = SessionStatus.READY
        self.session_manager.record_event(
            session.id,
            "session.runtime_started",
            {
                "session_id": session.id,
                "machine_id": session.owner_machine_id,
                "runtime_session_id": runtime_session_id,
                "working_dir": working_dir,
                "model_id": model,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.runtime_started",
            session.owner_machine_id,
            {"runtime_session_id": runtime_session_id},
        )
        try:
            await self.herdr.open_session_pane(session)
        except HerdrNotConfiguredError:
            logger.debug(
                "session_herdr_not_configured",
                session_id=session.id,
                machine_id=session.owner_machine_id,
            )
        except Exception as exc:  # noqa: BLE001 - pane is best effort
            logger.warning(
                "session_herdr_open_failed",
                session_id=session.id,
                machine_id=session.owner_machine_id,
                error=str(exc),
            )
            self.session_manager.record_event(
                session.id,
                "session.herdr_open_failed",
                {"error": str(exc)},
            )
        self.db.commit()
        self.db.refresh(session)

        if initial_prompt:
            await self.send_message(session, initial_prompt, actor="orchestrator")

        return session

    async def send_message(
        self,
        session: LogicalSession,
        text: str,
        actor: str = "user",
        request_id: Optional[str] = None,
    ) -> SessionMessage:
        if self.session_manager.is_request_processed(session.id, request_id):
            existing = self.local_messages(session.id, limit=1)
            if existing:
                return existing[-1]

        adapter = self._adapter_for_session(session)
        runtime_message_id = await adapter.send_message(session.runtime_session_id, text)

        message = SessionMessage(
            logical_session_id=session.id,
            role="user",
            text=text,
            runtime_message_id=runtime_message_id,
            source="telegram" if actor.startswith("telegram") else "api",
            extra={"request_id": request_id} if request_id else None,
        )
        self.db.add(message)

        old_status = session.status
        session.status = SessionStatus.RUNNING
        self.session_manager.record_event(
            session.id,
            "session.message_added",
            {
                "session_id": session.id,
                "role": "user",
                "text": text[:4000],
                "runtime_message_id": runtime_message_id,
                "request_id": request_id,
            },
        )
        if old_status != session.status:
            self.session_manager.record_event(
                session.id,
                "session.status_changed",
                {
                    "session_id": session.id,
                    "old_status": old_status.value,
                    "new_status": session.status.value,
                },
            )
        self.session_manager.record_audit(
            session.id,
            "session.message_sent",
            actor,
            {"length": len(text), "runtime_message_id": runtime_message_id},
        )
        self.db.commit()
        self.db.refresh(message)
        self.db.refresh(session)

        logger.info(
            "runtime_message_sent",
            session_id=session.id,
            actor=actor,
            length=len(text),
        )
        return message

    async def pause(
        self, session: LogicalSession, actor: str, request_id: Optional[str] = None
    ) -> LogicalSession:
        if self.session_manager.is_request_processed(session.id, request_id):
            return session
        adapter = self._adapter_for_session(session)
        try:
            await adapter.interrupt(session.runtime_session_id)
        except SessionNotFoundError:
            logger.warning("runtime_session_missing_on_pause", session_id=session.id)

        old_status = session.status
        session.status = SessionStatus.PAUSED
        self.session_manager.record_event(
            session.id,
            "session.status_changed",
            {
                "session_id": session.id,
                "old_status": old_status.value,
                "new_status": session.status.value,
                "reason": "user_pause",
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id, "session.paused", actor, {"reason": "user_pause"}
        )
        self.db.commit()
        self.db.refresh(session)
        return session

    async def resume(
        self, session: LogicalSession, actor: str, request_id: Optional[str] = None
    ) -> LogicalSession:
        if self.session_manager.is_request_processed(session.id, request_id):
            return session
        if session.status != SessionStatus.PAUSED:
            raise ValueError(f"Cannot resume session in status {session.status}")
        old_status = session.status
        session.status = SessionStatus.RUNNING
        self.session_manager.record_event(
            session.id,
            "session.status_changed",
            {
                "session_id": session.id,
                "old_status": old_status.value,
                "new_status": session.status.value,
                "reason": "user_resume",
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id, "session.resumed", actor, {"reason": "user_resume"}
        )
        self.db.commit()
        self.db.refresh(session)
        return session

    async def stop(
        self, session: LogicalSession, actor: str, request_id: Optional[str] = None
    ) -> LogicalSession:
        if self.session_manager.is_request_processed(session.id, request_id):
            return session
        adapter = self._adapter_for_session(session)
        try:
            await adapter.interrupt(session.runtime_session_id)
        except SessionNotFoundError:
            logger.warning("runtime_session_missing_on_stop", session_id=session.id)

        old_status = session.status
        session.status = SessionStatus.CANCELLED
        session.completed_at = datetime.now(timezone.utc)
        self.session_manager.record_event(
            session.id,
            "session.status_changed",
            {
                "session_id": session.id,
                "old_status": old_status.value,
                "new_status": session.status.value,
                "reason": "user_stop",
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id, "session.stopped", actor, {"reason": "user_stop"}
        )
        self.db.commit()
        self.db.refresh(session)
        return session

    async def complete(
        self,
        session: LogicalSession,
        actor: str,
        request_id: Optional[str] = None,
    ) -> LogicalSession:
        """Mark a session as completed after an explicit user decision."""
        if self.session_manager.is_request_processed(session.id, request_id):
            return session
        if session.status == SessionStatus.COMPLETED:
            return session
        if session.status == SessionStatus.CANCELLED:
            raise ValueError("Cannot complete a cancelled session")

        if session.runtime_session_id:
            adapter = self._adapter_for_session(session)
            try:
                await adapter.interrupt(session.runtime_session_id)
            except SessionNotFoundError:
                logger.warning("runtime_session_missing_on_complete", session_id=session.id)

        old_status = session.status
        session.status = SessionStatus.COMPLETED
        session.completed_at = datetime.now(timezone.utc)

        self.session_manager.record_event(
            session.id,
            "session.status_changed",
            {
                "session_id": session.id,
                "old_status": old_status.value,
                "new_status": session.status.value,
                "reason": "user_complete",
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.completed",
            actor,
            {"request_id": request_id},
        )
        self.db.commit()
        self.db.refresh(session)
        logger.info("session_completed", session_id=session.id, actor=actor)
        return session

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    async def list_messages(
        self,
        session: LogicalSession,
        limit: int = 20,
        refresh: bool = True,
    ) -> List[SessionMessage]:
        if refresh and session.runtime_session_id:
            await self.sync_session(session)

        return (
            self.db.query(SessionMessage)
            .filter(SessionMessage.logical_session_id == session.id)
            .order_by(SessionMessage.id.desc())
            .limit(limit)
            .all()[::-1]
        )

    def local_messages(self, session_id: str, limit: int = 20) -> List[SessionMessage]:
        return (
            self.db.query(SessionMessage)
            .filter(SessionMessage.logical_session_id == session_id)
            .order_by(SessionMessage.id.desc())
            .limit(limit)
            .all()[::-1]
        )

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------

    def list_permission_requests(
        self, session_id: str, status: Optional[str] = None
    ) -> List[PermissionRequest]:
        query = self.db.query(PermissionRequest).filter(
            PermissionRequest.logical_session_id == session_id
        )
        if status:
            query = query.filter(PermissionRequest.status == status)
        return query.order_by(PermissionRequest.id.desc()).all()

    async def decide_permission(
        self,
        session: LogicalSession,
        permission_id: str,
        approved: bool,
        actor: str,
        always: bool = False,
        request_id: Optional[str] = None,
    ) -> PermissionRequest:
        adapter = self._adapter_for_session(session)

        runtime_permissions = await adapter.list_permissions(session.runtime_session_id)
        runtime_request = next(
            (p for p in runtime_permissions if p.get("id") == permission_id), None
        )
        if runtime_request is None:
            raise ValueError(
                f"Permission {permission_id} is not pending in runtime "
                f"session {session.runtime_session_id}"
            )

        record = (
            self.db.query(PermissionRequest)
            .filter(
                and_(
                    PermissionRequest.logical_session_id == session.id,
                    PermissionRequest.runtime_permission_id == permission_id,
                )
            )
            .first()
        )
        if record is None:
            record = PermissionRequest(
                logical_session_id=session.id,
                runtime_permission_id=permission_id,
                action=runtime_request.get("action", "unknown"),
                resources=runtime_request.get("resources", []),
                extra=runtime_request,
                status="pending",
                expires_at=datetime.now(timezone.utc) + PERMISSION_TTL,
            )
            self.db.add(record)
            self.db.flush()

        if record.status != "pending":
            if request_id and record.request_id == request_id:
                return record
            raise ValueError(
                f"Permission {permission_id} is already {record.status}"
            )

        if record.expires_at and self._as_utc(record.expires_at) < datetime.now(timezone.utc):
            record.status = "expired"
            record.resolved_at = datetime.now(timezone.utc)
            self.db.commit()
            raise ValueError(f"Permission {permission_id} has expired")

        await adapter.request_permission_decision(
            session.runtime_session_id, permission_id, approved, always=always
        )

        record.status = "approved" if approved else "denied"
        record.resolved_at = datetime.now(timezone.utc)
        record.decided_by = actor
        record.request_id = request_id

        self.session_manager.record_event(
            session.id,
            "session.permission_resolved",
            {
                "session_id": session.id,
                "permission_id": permission_id,
                "approved": approved,
                "always": always,
                "actor": actor,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.permission_resolved",
            actor,
            {"permission_id": permission_id, "approved": approved, "always": always},
        )
        self._refresh_status_after_permission(session)
        self.db.commit()
        self.db.refresh(record)

        logger.info(
            "permission_resolved",
            session_id=session.id,
            permission_id=permission_id,
            approved=approved,
            actor=actor,
        )
        return record

    # ------------------------------------------------------------------
    # Forms (agent questions)
    # ------------------------------------------------------------------

    async def list_forms(self, session: LogicalSession) -> List[Dict[str, Any]]:
        adapter = self._adapter_for_session(session)
        return await adapter.list_forms(session.runtime_session_id)

    async def reply_form(
        self,
        session: LogicalSession,
        form_id: str,
        answer: Dict[str, Any],
        actor: str,
    ) -> None:
        adapter = self._adapter_for_session(session)
        await adapter.reply_form(session.runtime_session_id, form_id, answer)
        self.session_manager.record_event(
            session.id,
            "session.form_replied",
            {
                "session_id": session.id,
                "form_id": form_id,
                "actor": actor,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.form_replied",
            actor,
            {"form_id": form_id, "fields": list(answer.keys())},
        )
        if session.status == SessionStatus.WAITING_USER:
            session.status = SessionStatus.RUNNING
        self.db.commit()

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def _git_state(
        self, machine_id: str, working_dir: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        if not working_dir:
            return None
        try:
            return await self.herdr.git_status(machine_id, working_dir)
        except HerdrNotConfiguredError:
            # Machines without a helper cannot be git-validated; the caller
            # still has the model/target checks.
            return None
        except Exception as exc:  # noqa: BLE001
            if "Not a git repository" in str(exc):
                return None
            raise ValueError(
                f"Cannot verify git state on {machine_id}: {exc}"
            ) from exc

    async def _align_target_git(
        self,
        machine_id: str,
        target_dir: str,
        source_git: Optional[Dict[str, Any]],
        source_machine_id: str,
    ) -> None:
        """Bring a Syncthing-updated target checkout back to the source commit.

        Syncthing copies the working tree but not ``.git``.  The helper only
        resets when the target files are exactly the commit tree, so local
        work (or a diverged branch) is never discarded here; it returns a
        clear error instead.

        If the commit is not on origin (local-only repo or unpushed commit),
        the helper falls back to fetching it over SSH from the source machine.
        """
        if not source_git or not source_git.get("head"):
            return
        commit = source_git["head"]
        target_git = await self._git_state(machine_id, target_dir)
        if target_git and target_git.get("head") == commit:
            return
        try:
            aligned = await self.herdr.git_sync(
                machine_id,
                target_dir,
                commit,
                source_git.get("remote") or "",
                self._git_fetch_url(source_machine_id, source_git),
            )
        except Exception as exc:  # noqa: BLE001
            raise ValueError(str(exc)) from exc
        logger.info(
            "target_git_aligned",
            machine_id=machine_id,
            path=target_dir,
            commit=commit,
            result=aligned,
        )

    def _git_fetch_url(
        self, source_machine_id: str, source_git: Dict[str, Any]
    ) -> str:
        """SSH URL for a fallback fetch from the source checkout."""
        machine = (
            self.db.query(Machine)
            .filter(Machine.id == source_machine_id)
            .first()
        )
        if not machine or not machine.helper_api_url:
            return ""
        host = urlparse(machine.helper_api_url).hostname
        root = source_git.get("root") or source_git.get("path")
        if not host or not root:
            return ""
        user = settings.git_ssh_user or os.environ.get("USER") or "costa"
        return f"ssh://{user}@{host}{quote(root, safe='/')}"

    async def safe_point(
        self, session: LogicalSession, adapter: Optional[OpenCodeAdapter] = None
    ) -> Dict[str, Any]:
        """Check whether the runtime can be snapshotted/moved safely.

        Mirrors the protocol's admission rules: no active turn, no pending
        permissions/forms and no assistant message still streaming.
        """
        if not session.runtime_session_id:
            return {"safe": False, "reasons": ["session has no runtime"]}

        adapter = adapter or self._adapter_for_session(session)
        runtime_session = await adapter.get_session(session.runtime_session_id)
        time_data = runtime_session.get("time") or {}
        busy = int(time_data.get("busy") or 0)
        idle = int(time_data.get("idle") or 0)

        reasons: list[str] = []
        if busy and busy > idle:
            reasons.append("agent is still working")

        permissions = await adapter.list_permissions(session.runtime_session_id)
        if permissions:
            reasons.append(f"{len(permissions)} pending permission(s)")

        forms = await adapter.list_forms(session.runtime_session_id)
        if forms:
            reasons.append(f"{len(forms)} pending form(s)")

        messages = await adapter.list_messages(
            session.runtime_session_id, limit=5, order="desc"
        )
        if messages:
            latest = messages[0]
            if (
                latest.get("type") == "assistant"
                and not (latest.get("time") or {}).get("completed")
            ):
                reasons.append("assistant message is still streaming")

        return {"safe": not reasons, "reasons": reasons, "runtime": runtime_session}

    async def sync_session(self, session: LogicalSession) -> Dict[str, int]:
        self.last_sync_unreachable = False
        if not session.runtime_session_id:
            return {"messages_added": 0, "permissions_pending": 0, "forms_pending": 0}

        adapter = self._adapter_for_session(session)
        try:
            runtime_session = await adapter.get_session(session.runtime_session_id)
        except SessionNotFoundError:
            logger.warning("runtime_session_gone", session_id=session.id)
            return {"messages_added": 0, "permissions_pending": 0, "forms_pending": 0}
        except (AdapterError, ConnectionError) as exc:
            self.last_sync_unreachable = True
            logger.warning(
                "runtime_sync_failed", session_id=session.id, error=str(exc)
            )
            return {"messages_added": 0, "permissions_pending": 0, "forms_pending": 0}

        messages_added = await self._sync_messages(session, adapter)
        await self._sync_permissions(session, adapter)
        await self._expire_permissions(session, adapter)
        permissions_pending = (
            self.db.query(PermissionRequest)
            .filter(
                and_(
                    PermissionRequest.logical_session_id == session.id,
                    PermissionRequest.status == "pending",
                )
            )
            .count()
        )
        forms_pending = await self._sync_forms(session, adapter)
        self._record_usage(session, runtime_session)

        self._apply_runtime_status(
            session, runtime_session, permissions_pending, forms_pending
        )
        self.db.commit()
        self.db.refresh(session)

        return {
            "messages_added": messages_added,
            "permissions_pending": permissions_pending,
            "forms_pending": forms_pending,
        }

    async def _sync_messages(
        self,
        session: LogicalSession,
        adapter: OpenCodeAdapter,
        notify: bool = True,
    ) -> int:
        messages = await adapter.list_messages(
            session.runtime_session_id, limit=50, order="desc"
        )
        if not messages:
            return 0

        added = 0
        for raw in reversed(messages):
            runtime_id = raw.get("id")
            if not runtime_id:
                continue
            role, text = self._message_role_and_text(raw)
            completed = role != "assistant" or self._assistant_completed(raw)
            # Assistant text is assembled from streaming parts: early polls may
            # contain only tool markers, and the final answer is appended after
            # them.  Emit once the turn is complete and there is real text, so
            # gateways neither miss the answer nor receive tool noise.
            should_notify = (
                notify
                and completed
                and role in ("user", "assistant")
                and self._has_human_text(text)
            )
            existing = (
                self.db.query(SessionMessage)
                .filter(
                    and_(
                        SessionMessage.logical_session_id == session.id,
                        SessionMessage.runtime_message_id == runtime_id,
                    )
                )
                .first()
            )
            if existing:
                extra = dict(existing.extra or {})
                if "emitted" in extra:
                    emitted = bool(extra["emitted"])
                else:
                    # Rows written before delivery tracking existed were
                    # already delivered by the old sync loop.  Do not replay
                    # the recent history after an upgrade.
                    emitted = True
                    extra["emitted"] = True
                if (existing.text or "") != text:
                    existing.text = text
                extra["completed"] = completed
                if should_notify and not emitted:
                    self._emit_message_added(session.id, role, text, runtime_id, raw)
                    extra["emitted"] = True
                # Assign a fresh dict once: SQLAlchemy does not track in-place
                # mutations of a JSON column.
                if extra != (existing.extra or {}):
                    existing.extra = extra
                continue

            message = SessionMessage(
                logical_session_id=session.id,
                role=role,
                text=text,
                runtime_message_id=runtime_id,
                source="runtime",
                extra={
                    "type": raw.get("type"),
                    "completed": completed,
                    # History imported during a transfer must not be re-sent
                    # to the gateway by the next regular sync.
                    "emitted": not notify,
                },
            )
            self.db.add(message)
            added += 1
            if should_notify:
                self._emit_message_added(session.id, role, text, runtime_id, raw)
                message.extra = {**(message.extra or {}), "emitted": True}
                if role == "assistant":
                    self.session_manager.record_event(
                        session.id,
                        "session.progress",
                        {
                            "session_id": session.id,
                            "text": text[:1000],
                            "runtime_message_id": runtime_id,
                        },
                    )

        latest = messages[0].get("id")
        if latest:
            session.runtime_last_message_id = latest

        return added

    async def _sync_permissions(
        self, session: LogicalSession, adapter: OpenCodeAdapter
    ) -> int:
        runtime_permissions = await adapter.list_permissions(session.runtime_session_id)
        runtime_by_id = {p.get("id"): p for p in runtime_permissions if p.get("id")}

        for permission_id, raw in runtime_by_id.items():
            record = (
                self.db.query(PermissionRequest)
                .filter(
                    and_(
                        PermissionRequest.logical_session_id == session.id,
                        PermissionRequest.runtime_permission_id == permission_id,
                    )
                )
                .first()
            )
            if record:
                continue
            record = PermissionRequest(
                logical_session_id=session.id,
                runtime_permission_id=permission_id,
                action=raw.get("action", "unknown"),
                resources=raw.get("resources", []),
                extra=raw,
                status="pending",
                expires_at=datetime.now(timezone.utc) + PERMISSION_TTL,
            )
            self.db.add(record)
            self.session_manager.record_event(
                session.id,
                "session.permission_requested",
                {
                    "session_id": session.id,
                    "permission_id": permission_id,
                    "action": raw.get("action"),
                    "resources": raw.get("resources", []),
                    "message": raw.get("message"),
                    "metadata": raw.get("metadata"),
                    "expires_in_seconds": int(PERMISSION_TTL.total_seconds()),
                },
            )

        pending = (
            self.db.query(PermissionRequest)
            .filter(
                and_(
                    PermissionRequest.logical_session_id == session.id,
                    PermissionRequest.status == "pending",
                )
            )
            .all()
        )
        for record in pending:
            if record.runtime_permission_id not in runtime_by_id:
                record.status = "resolved_externally"
                record.resolved_at = datetime.now(timezone.utc)
                self.session_manager.record_event(
                    session.id,
                    "session.permission_resolved",
                    {
                        "session_id": session.id,
                        "permission_id": record.runtime_permission_id,
                        "approved": None,
                        "reason": "resolved_externally",
                    },
                )

        return len(runtime_by_id)

    async def _expire_permissions(
        self, session: LogicalSession, adapter: OpenCodeAdapter
    ) -> None:
        """Auto-deny permissions that exceeded their local TTL."""
        now = datetime.now(timezone.utc)
        expired = (
            self.db.query(PermissionRequest)
            .filter(
                and_(
                    PermissionRequest.logical_session_id == session.id,
                    PermissionRequest.status == "pending",
                    PermissionRequest.expires_at.isnot(None),
                )
            )
            .all()
        )
        for record in expired:
            if self._as_utc(record.expires_at) >= now:
                continue
            try:
                await adapter.request_permission_decision(
                    session.runtime_session_id,
                    record.runtime_permission_id,
                    approved=False,
                )
            except Exception as exc:  # noqa: BLE001 - runtime may already be gone
                logger.warning(
                    "permission_auto_deny_failed",
                    session_id=session.id,
                    permission_id=record.runtime_permission_id,
                    error=str(exc),
                )
            record.status = "expired"
            record.resolved_at = now
            self.session_manager.record_event(
                session.id,
                "session.permission_resolved",
                {
                    "session_id": session.id,
                    "permission_id": record.runtime_permission_id,
                    "approved": False,
                    "reason": "timeout",
                },
            )
            self.session_manager.record_audit(
                session.id,
                "session.permission_expired",
                "orchestrator",
                {"permission_id": record.runtime_permission_id},
            )
            logger.info(
                "permission_expired",
                session_id=session.id,
                permission_id=record.runtime_permission_id,
            )

    async def _sync_forms(
        self, session: LogicalSession, adapter: OpenCodeAdapter
    ) -> int:
        forms = await adapter.list_forms(session.runtime_session_id)
        current_ids: set[str] = set()
        for form in forms:
            form_id = form.get("id")
            if not form_id:
                continue
            current_ids.add(form_id)
            already = (
                self.db.query(SessionMessage.id)
                .filter(SessionMessage.logical_session_id == session.id)
                .filter(SessionMessage.runtime_message_id == f"form:{form_id}")
                .first()
            )
            if already:
                continue
            payload = {
                "session_id": session.id,
                "form_id": form_id,
                "title": form.get("title"),
                "description": form.get("description"),
                "fields": form.get("fields"),
            }
            self.session_manager.record_event(
                session.id, "session.form_requested", payload
            )
            self.session_manager.record_event(
                session.id, "session.question_asked", payload
            )
            # Marker so the notification is emitted once.
            self.db.add(
                SessionMessage(
                    logical_session_id=session.id,
                    role="system",
                    text=f"Form requested: {form.get('title') or form_id}",
                    runtime_message_id=f"form:{form_id}",
                    source="orchestrator",
                )
            )

        # A form that disappeared from the runtime was answered or cancelled
        # outside Telegram.  Emit one resolution event per marker.
        markers = (
            self.db.query(SessionMessage)
            .filter(
                and_(
                    SessionMessage.logical_session_id == session.id,
                    SessionMessage.runtime_message_id.like("form:%"),
                )
            )
            .all()
        )
        for marker in markers:
            form_id = (marker.runtime_message_id or "")[5:]
            if not form_id or form_id in current_ids:
                continue
            extra = dict(marker.extra or {})
            if extra.get("resolved"):
                continue
            extra["resolved"] = True
            marker.extra = extra
            self.session_manager.record_event(
                session.id,
                "session.form_resolved",
                {
                    "session_id": session.id,
                    "form_id": form_id,
                    "reason": "resolved_externally",
                },
            )
        return len(forms)

    def _apply_runtime_status(
        self,
        session: LogicalSession,
        runtime_session: Dict[str, Any],
        permissions_pending: int,
        forms_pending: int,
    ) -> None:
        if session.status in [
            SessionStatus.PAUSED,
            SessionStatus.CANCELLED,
            SessionStatus.COMPLETED,
            SessionStatus.FAILED,
            SessionStatus.TRANSFER_PREPARING,
            SessionStatus.TRANSFER_VALIDATING,
            SessionStatus.TRANSFER_COMMITTED,
        ]:
            return

        new_status = SessionStatus.RUNNING
        if permissions_pending:
            new_status = SessionStatus.WAITING_PERMISSION
        elif forms_pending:
            new_status = SessionStatus.WAITING_USER
        elif runtime_session.get("outcome") == "failed":
            new_status = SessionStatus.FAILED
            session.completed_at = datetime.now(timezone.utc)

        if new_status == session.status:
            return

        old_status = session.status
        session.status = new_status
        self.session_manager.record_event(
            session.id,
            "session.status_changed",
            {
                "session_id": session.id,
                "old_status": old_status.value,
                "new_status": new_status.value,
                "reason": "runtime_sync",
            },
        )

    def _refresh_status_after_permission(self, session: LogicalSession) -> None:
        remaining = (
            self.db.query(PermissionRequest)
            .filter(
                and_(
                    PermissionRequest.logical_session_id == session.id,
                    PermissionRequest.status == "pending",
                )
            )
            .count()
        )
        if remaining == 0 and session.status == SessionStatus.WAITING_PERMISSION:
            session.status = SessionStatus.RUNNING

    # ------------------------------------------------------------------
    # Transfer
    # ------------------------------------------------------------------

    async def activate(
        self,
        session: LogicalSession,
        target_machine_id: str,
        actor: str,
        request_id: Optional[str] = None,
    ) -> LogicalSession:
        """Reopen a finished session on a machine, transferring history if needed."""
        if request_id and (
            self.session_manager.has_event(
                session.id, "session.reopened", request_id
            )
            or self.session_manager.has_event(
                session.id, "session.transfer_completed", request_id
            )
            or self.session_manager.has_event(
                session.id, "session.restored", request_id
            )
        ):
            return session

        if session.archived_at is not None:
            from app.services.snapshot_service import SnapshotError, SnapshotService

            snapshots = SnapshotService(self.db)
            if snapshots.latest_snapshot(session.id) is not None:
                try:
                    return await snapshots.restore(
                        session,
                        target_machine_id,
                        actor,
                        request_id=request_id,
                    )
                except SnapshotError as exc:
                    raise ValueError(str(exc)) from exc

        if not session.runtime_session_id:
            raise ValueError("Session has no runtime to reopen")

        if target_machine_id != session.owner_machine_id:
            return await self.transfer_runtime(
                session,
                target_machine_id,
                actor=actor,
                request_id=request_id,
            )

        # A closed machine must fail in seconds, not after the adapter's 30s
        # timeout, and it must not be reported as a successful reopen.
        try:
            await asyncio.wait_for(
                self._adapter_for_session(session).get_session(
                    session.runtime_session_id
                ),
                timeout=PREFLIGHT_TIMEOUT,
            )
        except asyncio.TimeoutError as exc:
            raise ValueError(
                f"Machine {target_machine_id} is unreachable: runtime did not answer. "
                "Choose another machine."
            ) from exc
        except SessionNotFoundError as exc:
            raise ValueError(
                f"Runtime session no longer exists on {target_machine_id}."
            ) from exc
        except (AdapterError, ConnectionError) as exc:
            raise ValueError(
                f"Machine {target_machine_id} is unreachable: {exc}. "
                "Choose another machine."
            ) from exc

        try:
            await asyncio.wait_for(
                self.herdr.get_client(target_machine_id).panes(),
                timeout=PREFLIGHT_TIMEOUT,
            )
        except HerdrNotConfiguredError:
            logger.debug(
                "herdr_target_pane_not_configured",
                session_id=session.id,
                machine_id=target_machine_id,
            )
        except Exception as exc:  # noqa: BLE001
            raise TargetUnavailableError(
                target_machine_id,
                f"Herdr helper on {target_machine_id} is unreachable; "
                "the pane cannot be opened.",
            ) from exc

        if session.archived_at is not None:
            session.archived_at = None
        await self._ensure_dir(session.owner_machine_id, session.working_dir)
        old_status = session.status
        session.status = SessionStatus.READY
        session.completed_at = None
        self.session_manager.record_event(
            session.id,
            "session.reopened",
            {
                "session_id": session.id,
                "machine_id": target_machine_id,
                "old_status": old_status.value,
                "request_id": request_id,
            },
        )
        self.session_manager.record_audit(
            session.id,
            "session.reopened",
            actor,
            {"old_status": old_status.value, "machine_id": target_machine_id},
        )
        self.db.commit()
        try:
            await self.herdr.open_session_pane(session)
        except HerdrNotConfiguredError:
            logger.debug(
                "herdr_target_pane_not_configured",
                session_id=session.id,
                machine_id=target_machine_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "session_pane_reopen_failed", session_id=session.id, error=str(exc)
            )
            raise ValueError(
                f"Session was reopened on {target_machine_id}, but the pane "
                f"could not be opened: {exc}"
            ) from exc
        self.db.refresh(session)
        return session

    async def transfer_runtime(
        self,
        session: LogicalSession,
        target_machine_id: str,
        actor: str,
        working_dir: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> LogicalSession:
        if request_id and self.session_manager.has_event(
            session.id, "session.transfer_completed", request_id
        ):
            return session
        if not session.runtime_session_id:
            raise ValueError("Session has no runtime to transfer")
        if target_machine_id == session.owner_machine_id:
            raise ValueError("Target machine is the current owner")

        source_adapter = self._adapter_for_session(session)
        target_adapter = self.get_adapter(target_machine_id)
        old_owner = session.owner_machine_id
        target_dir = working_dir or session.working_dir
        if not target_dir:
            raise ValueError("Session has no working directory for import")

        # Fail in seconds when the source is a closed machine instead of
        # waiting for the 30s interrupt timeout and then reporting a bogus
        # success on the gateway's retry.
        try:
            await asyncio.wait_for(
                source_adapter.get_session(session.runtime_session_id),
                timeout=PREFLIGHT_TIMEOUT,
            )
        except asyncio.TimeoutError as exc:
            raise ValueError(
                f"Source machine {old_owner} is unreachable: the runtime did not "
                "answer. The session cannot be exported; reopen it on that machine "
                "or create a new one."
            ) from exc
        except SessionNotFoundError as exc:
            raise ValueError(
                f"Runtime session no longer exists on {old_owner}; nothing to export."
            ) from exc
        except (AdapterError, ConnectionError) as exc:
            raise ValueError(
                f"Source machine {old_owner} is unreachable: {exc}. "
                "The session cannot be exported."
            ) from exc

        try:
            await asyncio.wait_for(
                self.herdr.get_client(target_machine_id).panes(),
                timeout=PREFLIGHT_TIMEOUT,
            )
        except HerdrNotConfiguredError:
            logger.debug(
                "herdr_target_pane_not_configured",
                session_id=session.id,
                machine_id=target_machine_id,
            )
        except Exception as exc:  # noqa: BLE001
            raise TargetUnavailableError(
                target_machine_id,
                f"Herdr helper on {target_machine_id} is unreachable; "
                "the pane cannot be opened.",
            ) from exc

        safe = await self.safe_point(session, source_adapter)
        if not safe["safe"]:
            raise ValueError(
                "Session is not at a safe point: " + "; ".join(safe["reasons"])
            )

        source_git = await self._git_state(old_owner, session.working_dir)
        if source_git and source_git.get("dirty"):
            changed = ", ".join(source_git.get("changed_files") or [])[:300]
            raise ValueError(
                "Source working tree is dirty; commit or stash changes first"
                + (f": {changed}" if changed else "")
            )

        await self._ensure_dir(target_machine_id, target_dir)
        await self._align_target_git(
            target_machine_id, target_dir, source_git, old_owner
        )
        target_git = await self._git_state(target_machine_id, target_dir)
        if target_git and target_git.get("dirty"):
            changed = ", ".join(target_git.get("changed_files") or [])[:300]
            raise ValueError(
                f"Target working tree on {target_machine_id} is dirty; "
                "commit or stash changes first"
                + (f": {changed}" if changed else "")
            )
        if source_git and target_git:
            if source_git.get("head") != target_git.get("head"):
                raise ValueError(
                    f"Target repository is at {target_git.get('head')}, source "
                    f"expects {source_git.get('head')}. Checkout the required "
                    "commit first."
                )
        elif source_git and not target_git:
            raise ValueError(
                f"Working directory on {target_machine_id} is not a git repository"
            )

        # Fail before interrupting the source if the target cannot run the
        # session's model. Model/compute parity is a hard requirement.
        if session.model_id:
            try:
                target_models = await target_adapter.list_model_details()
            except Exception as exc:
                raise ValueError(
                    f"Cannot inspect models on {target_machine_id}: {exc}"
                ) from exc
            available = [
                model
                for model in target_models
                if model.get("enabled") is not False
                and model.get("status") != "deprecated"
            ]
            if not any(
                model.get("id") == session.model_id
                and (
                    not session.provider_id
                    or model.get("providerID") == session.provider_id
                )
                for model in available
            ):
                raise ValueError(
                    f"Model {session.provider_id or ''}/{session.model_id} "
                    f"is not available on {target_machine_id}"
                )

        self.session_manager.record_event(
            session.id,
            "session.transfer_started",
            {
                "session_id": session.id,
                "from_machine": old_owner,
                "to_machine": target_machine_id,
                "request_id": request_id,
            },
        )
        self.db.commit()

        try:
            # Safe point: stop the current generation before exporting.
            try:
                await source_adapter.interrupt(session.runtime_session_id)
            except SessionNotFoundError:
                pass

            data = await source_adapter.export_session(session.runtime_session_id)
            redacted, vault_ref = self.credentials.redact_transcript(
                data, session.id
            )
            if vault_ref:
                self.session_manager.record_event(
                    session.id,
                    "session.secrets_redacted",
                    {
                        "session_id": session.id,
                        "count": vault_ref["count"],
                    },
                )
            if not self.credentials.check_transcript_for_secrets(
                json.dumps(redacted, default=str), []
            ):
                raise ValueError(
                    "Transfer transcript still contains unredacted secrets"
                )
            try:
                resolved = self.credentials.resolve_transcript(
                    redacted, vault_ref
                )
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    f"Transfer secret vault resolution failed: {exc}"
                ) from exc

            new_runtime_id = await target_adapter.import_session(
                resolved, target_dir
            )

            transferred = self.session_manager.transfer_lease(
                session_id=session.id,
                from_machine_id=old_owner,
                to_machine_id=target_machine_id,
                current_lease_epoch=session.lease_epoch,
                request_id=request_id,
            )
            transferred.runtime_session_id = new_runtime_id
            transferred.working_dir = target_dir
            transferred.status = SessionStatus.READY
            transferred.completed_at = None
            transferred.archived_at = None

            # Herdr panes are machine-local: close the old one and open a new
            # pane bound to the imported runtime on the target.
            old_pane = transferred.herdr_pane_id
            old_workspace = transferred.herdr_workspace_id
            old_pane_machine = transferred.herdr_machine_id
            if old_pane:
                transferred.herdr_pane_id = None
                transferred.herdr_workspace_id = None
                transferred.herdr_machine_id = None
                try:
                    await self.herdr.get_client(
                        old_pane_machine or old_owner
                    ).close_pane(old_pane, old_workspace)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "herdr_old_pane_close_failed",
                        session_id=session.id,
                        pane_id=old_pane,
                        error=str(exc),
                    )
            try:
                await self.herdr.open_session_pane(transferred)
            except HerdrNotConfiguredError:
                logger.debug(
                    "herdr_target_pane_not_configured",
                    session_id=session.id,
                    machine_id=target_machine_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "herdr_target_pane_open_failed",
                    session_id=session.id,
                    machine_id=target_machine_id,
                    error=str(exc),
                )
                self.session_manager.record_event(
                    session.id,
                    "session.herdr_open_failed",
                    {"error": str(exc), "machine_id": target_machine_id},
                )

            # The imported runtime already carries the transcript.  Rebuild the
            # local index silently so subsequent syncs do not re-deliver the
            # whole history into Telegram as new messages.
            from sqlalchemy import delete as sql_delete

            self.db.execute(
                sql_delete(SessionMessage).where(
                    SessionMessage.logical_session_id == session.id
                )
            )
            self.db.flush()
            try:
                await self._sync_messages(transferred, target_adapter, notify=False)
            except Exception as exc:  # noqa: BLE001 - transfer may still succeed
                logger.warning(
                    "transfer_history_seed_failed",
                    session_id=session.id,
                    error=str(exc),
                )

            payload = {
                "session_id": session.id,
                "from_machine": old_owner,
                "to_machine": target_machine_id,
                "runtime_session_id": new_runtime_id,
                "request_id": request_id,
            }
            self.session_manager.record_event(
                session.id, "session.runtime_transferred", payload
            )
            self.session_manager.record_event(
                session.id, "session.transfer_completed", payload
            )
            self.session_manager.record_audit(
                session.id,
                "session.transfer_completed",
                actor,
                payload,
            )
            self.db.commit()
            self.db.refresh(transferred)

            logger.info(
                "runtime_transferred",
                session_id=session.id,
                from_machine=old_owner,
                to_machine=target_machine_id,
                runtime_session_id=new_runtime_id,
            )
            return transferred

        except Exception as exc:
            self.db.rollback()
            current = self.session_manager.get_session(session.id)
            if current is not None:
                self.session_manager.record_event(
                    current.id,
                    "session.transfer_failed",
                    {
                        "session_id": current.id,
                        "from_machine": old_owner,
                        "to_machine": target_machine_id,
                        "request_id": request_id,
                        "error": str(exc),
                    },
                )
                self.session_manager.record_audit(
                    current.id,
                    "session.transfer_failed",
                    actor,
                    {
                        "from_machine": old_owner,
                        "to_machine": target_machine_id,
                        "request_id": request_id,
                        "error": str(exc),
                    },
                )
                self.db.commit()
            raise

    # ------------------------------------------------------------------
    # Usage
    # ------------------------------------------------------------------

    def _record_usage(self, session: LogicalSession, runtime_session: Dict[str, Any]) -> None:
        """Persist the delta between runtime counters and recorded usage."""
        from decimal import Decimal

        from sqlalchemy import func

        from app.models.usage import UsageRecord
        from app.schemas.usage import UsageRecordCreate
        from app.services.usage_service import UsageService

        tokens = runtime_session.get("tokens") or {}
        cache = tokens.get("cache") or {}
        runtime_values = {
            "tokens_input": tokens.get("input") or 0,
            "tokens_output": tokens.get("output") or 0,
            "tokens_cached": cache.get("read") or 0,
            "tokens_reasoning": tokens.get("reasoning") or 0,
        }
        runtime_cost = runtime_session.get("cost")

        recorded = (
            self.db.query(
                func.coalesce(func.sum(UsageRecord.tokens_input), 0),
                func.coalesce(func.sum(UsageRecord.tokens_output), 0),
                func.coalesce(func.sum(UsageRecord.tokens_cached), 0),
                func.coalesce(func.sum(UsageRecord.tokens_reasoning), 0),
                func.coalesce(func.sum(UsageRecord.cost_amount), 0),
            )
            .filter(UsageRecord.session_id == session.id)
            .first()
        )
        deltas = {
            "tokens_input": int(runtime_values["tokens_input"]) - int(recorded[0] or 0),
            "tokens_output": int(runtime_values["tokens_output"]) - int(recorded[1] or 0),
            "tokens_cached": int(runtime_values["tokens_cached"]) - int(recorded[2] or 0),
            "tokens_reasoning": int(runtime_values["tokens_reasoning"]) - int(recorded[3] or 0),
        }
        cost_delta = (
            Decimal(str(runtime_cost)) - Decimal(str(recorded[4] or 0))
            if runtime_cost is not None
            else Decimal(0)
        )

        if all(value <= 0 for value in deltas.values()) and cost_delta <= 0:
            return

        from app.models.providers import Account, Provider

        provider_id = (
            session.provider_id
            if session.provider_id
            and self.db.query(Provider.id).filter(Provider.id == session.provider_id).first()
            else None
        )
        account_id = (
            session.account_id
            if session.account_id
            and self.db.query(Account.id).filter(Account.id == session.account_id).first()
            else None
        )

        usage_record = UsageService(self.db).record_usage(
            UsageRecordCreate(
                session_id=session.id,
                project_id=session.project_id,
                provider_id=provider_id,
                account_id=account_id,
                model_id=session.model_id,
                tokens_input=max(deltas["tokens_input"], 0),
                tokens_output=max(deltas["tokens_output"], 0),
                tokens_cached=max(deltas["tokens_cached"], 0),
                tokens_reasoning=max(deltas["tokens_reasoning"], 0),
                requests_count=1,
                cost_amount=float(cost_delta) if cost_delta > 0 else None,
                currency="USD" if cost_delta > 0 else None,
                source="runtime_metadata",
                confidence_status="reported",
                observed_at=datetime.now(timezone.utc),
            )
        )
        self.session_manager.record_event(
            session.id,
            "session.usage_updated",
            {
                "session_id": session.id,
                "usage_id": usage_record.id,
                "tokens_input": usage_record.tokens_input,
                "tokens_output": usage_record.tokens_output,
                "tokens_cached": usage_record.tokens_cached,
                "tokens_reasoning": usage_record.tokens_reasoning,
                "cost_amount": float(usage_record.cost_amount) if usage_record.cost_amount is not None else None,
                "currency": usage_record.currency,
            },
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _assistant_completed(raw: Dict[str, Any]) -> bool:
        """Return True when OpenCode has finished streaming the message."""
        return bool((raw.get("time") or {}).get("completed"))

    @staticmethod
    def _has_human_text(text: str) -> bool:
        """Return True when the message has content besides tool markers."""
        return any(
            line.strip() and not line.strip().startswith("[tool]")
            for line in (text or "").splitlines()
        )

    def _emit_message_added(
        self,
        session_id: str,
        role: str,
        text: str,
        runtime_id: str,
        raw: Dict[str, Any],
    ) -> None:
        self.session_manager.record_event(
            session_id,
            "session.message_added",
            {
                "session_id": session_id,
                "role": role,
                "text": text or "",
                "runtime_message_id": runtime_id,
                "runtime_type": raw.get("type"),
            },
        )

    @staticmethod
    def _message_role_and_text(raw: Dict[str, Any]) -> Tuple[str, str]:
        message_type = raw.get("type")
        if message_type == "user":
            return "user", raw.get("text") or ""

        if message_type == "assistant":
            parts: List[str] = []
            for item in raw.get("content") or []:
                item_type = item.get("type")
                if item_type == "text" and item.get("text"):
                    parts.append(item["text"])
                elif item_type == "tool":
                    state = item.get("state") or {}
                    parts.append(
                        f"[tool] {item.get('name', 'tool')} "
                        f"({state.get('status', 'unknown')})"
                    )
            return "assistant", "\n".join(parts)

        if message_type == "idle":
            return "system", f"[idle] {raw.get('outcome', 'unknown')}"
        if message_type in ("system", "synthetic", "skill"):
            return "system", raw.get("text") or raw.get("description") or ""

        return message_type or "system", raw.get("text") or ""
