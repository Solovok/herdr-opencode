from sqlalchemy.orm import Session
from sqlalchemy import and_
from app.models.core import LogicalSession, SessionStatus, Event, AuditRecord
from app.schemas.core import SessionCreate, SessionPauseRequest, SessionResumeRequest
from app.core.logging import get_logger
from datetime import datetime, timezone
from typing import Optional, List
import uuid


logger = get_logger(__name__)


class SessionManager:
    """Manages logical session lifecycle and state transitions."""

    def __init__(self, db: Session):
        self.db = db

    def create_session(self, session_data: SessionCreate) -> LogicalSession:
        """Create a new logical session."""
        session = LogicalSession(
            id=session_data.id,
            project_id=session_data.project_id,
            owner_machine_id=session_data.owner_machine_id,
            status=SessionStatus.CREATED,
            lease_epoch=0,
            runtime_type=session_data.runtime_type,
            working_dir=session_data.working_dir,
            backend_id=session_data.backend_id,
            provider_id=session_data.provider_id,
            account_id=session_data.account_id,
            model_id=session_data.model_id,
        )

        self.db.add(session)

        # Create event atomically
        self._add_event(
            session_id=session.id,
            event_type="session.created",
            payload={
                "session_id": session.id,
                "project_id": session.project_id,
                "owner_machine_id": session.owner_machine_id,
                "runtime_type": session.runtime_type,
            }
        )

        # Audit log
        self._add_audit(
            session_id=session.id,
            action_type="session.created",
            actor=session.owner_machine_id,
            details={"session_id": session.id}
        )

        self.db.commit()
        self.db.refresh(session)

        logger.info("session_created", session_id=session.id,
                   project_id=session.project_id,
                   owner_machine_id=session.owner_machine_id)

        return session

    def get_session(self, session_id: str) -> Optional[LogicalSession]:
        """Get session by ID."""
        return self.db.query(LogicalSession).filter(
            LogicalSession.id == session_id
        ).first()

    def list_sessions(
        self,
        project_id: Optional[str] = None,
        status: Optional[SessionStatus] = None,
        owner_machine_id: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 100,
        offset: int = 0
    ) -> List[LogicalSession]:
        """List sessions with filters."""
        query = self.db.query(LogicalSession)

        if not include_archived:
            query = query.filter(LogicalSession.archived_at.is_(None))
        if project_id:
            query = query.filter(LogicalSession.project_id == project_id)
        if status:
            query = query.filter(LogicalSession.status == status)
        if owner_machine_id:
            query = query.filter(LogicalSession.owner_machine_id == owner_machine_id)

        return query.order_by(LogicalSession.created_at.desc()).limit(limit).offset(offset).all()

    def archive_session(self, session_id: str, actor: str) -> LogicalSession:
        """Hide a finished session from the active list without deleting audit data."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")
        if session.archived_at is not None:
            return session

        session.archived_at = datetime.utcnow()
        self._add_event(
            session_id=session_id,
            event_type="session.archived",
            payload={"session_id": session_id, "status": session.status.value},
        )
        self._add_audit(
            session_id=session_id,
            action_type="session.archived",
            actor=actor,
            details={"status": session.status.value},
        )
        self.db.commit()
        self.db.refresh(session)
        return session

    def unarchive_session(self, session_id: str, actor: str) -> LogicalSession:
        """Restore an archived session to the active list."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")
        if session.archived_at is None:
            return session

        session.archived_at = None
        self._add_event(
            session_id=session_id,
            event_type="session.unarchived",
            payload={"session_id": session_id, "status": session.status.value},
        )
        self._add_audit(
            session_id=session_id,
            action_type="session.unarchived",
            actor=actor,
            details={"status": session.status.value},
        )
        self.db.commit()
        self.db.refresh(session)
        return session

    def pause_session(
        self,
        session_id: str,
        request: SessionPauseRequest,
        actor: str
    ) -> LogicalSession:
        """Pause a session (idempotent)."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Check idempotency
        if self._is_request_processed(session_id, request.request_id):
            logger.info("pause_request_duplicate", session_id=session_id,
                       request_id=request.request_id)
            return session

        # Validate state
        if session.status in [SessionStatus.PAUSED, SessionStatus.COMPLETED,
                             SessionStatus.FAILED, SessionStatus.CANCELLED]:
            logger.warning("pause_invalid_state", session_id=session_id,
                          status=session.status)
            raise ValueError(f"Cannot pause session in status {session.status}")

        old_status = session.status
        session.status = SessionStatus.PAUSED

        self._add_event(
            session_id=session_id,
            event_type="session.status_changed",
            payload={
                "session_id": session_id,
                "old_status": old_status.value,
                "new_status": SessionStatus.PAUSED.value,
                "request_id": request.request_id,
            }
        )

        self._add_audit(
            session_id=session_id,
            action_type="session.paused",
            actor=actor,
            details={"request_id": request.request_id, "old_status": old_status.value}
        )

        self._mark_request_processed(session_id, request.request_id)

        self.db.commit()
        self.db.refresh(session)

        logger.info("session_paused", session_id=session_id, actor=actor)

        return session

    def resume_session(
        self,
        session_id: str,
        request: SessionResumeRequest,
        actor: str
    ) -> LogicalSession:
        """Resume a paused session (idempotent)."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Check idempotency
        if self._is_request_processed(session_id, request.request_id):
            logger.info("resume_request_duplicate", session_id=session_id,
                       request_id=request.request_id)
            return session

        # Validate state
        if session.status != SessionStatus.PAUSED:
            logger.warning("resume_invalid_state", session_id=session_id,
                          status=session.status)
            raise ValueError(f"Cannot resume session in status {session.status}")

        old_status = session.status
        session.status = SessionStatus.READY

        # Change owner if requested
        old_owner = session.owner_machine_id
        if request.machine_id and request.machine_id != session.owner_machine_id:
            session.owner_machine_id = request.machine_id
            session.lease_epoch += 1

        self._add_event(
            session_id=session_id,
            event_type="session.status_changed",
            payload={
                "session_id": session_id,
                "old_status": old_status.value,
                "new_status": SessionStatus.READY.value,
                "old_owner": old_owner,
                "new_owner": session.owner_machine_id,
                "lease_epoch": session.lease_epoch,
                "request_id": request.request_id,
            }
        )

        self._add_audit(
            session_id=session_id,
            action_type="session.resumed",
            actor=actor,
            details={
                "request_id": request.request_id,
                "old_status": old_status.value,
                "old_owner": old_owner,
                "new_owner": session.owner_machine_id,
            }
        )

        self._mark_request_processed(session_id, request.request_id)

        self.db.commit()
        self.db.refresh(session)

        logger.info("session_resumed", session_id=session_id, actor=actor,
                   owner=session.owner_machine_id)

        return session

    def update_heartbeat(self, session_id: str, machine_id: str, lease_epoch: int) -> bool:
        """Update session heartbeat. Returns False if lease is stale."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Check lease
        if session.lease_epoch != lease_epoch:
            logger.warning("heartbeat_stale_lease", session_id=session_id,
                          current_epoch=session.lease_epoch, provided_epoch=lease_epoch)
            return False

        if session.owner_machine_id != machine_id:
            logger.warning("heartbeat_wrong_owner", session_id=session_id,
                          current_owner=session.owner_machine_id, provided_machine=machine_id)
            return False

        session.last_heartbeat_at = datetime.utcnow()
        self.db.commit()

        return True

    def transfer_lease(
        self,
        session_id: str,
        from_machine_id: str,
        to_machine_id: str,
        current_lease_epoch: int,
        request_id: Optional[str] = None,
    ) -> LogicalSession:
        """Atomically transfer session lease to another machine."""
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Validate current lease
        if session.owner_machine_id != from_machine_id:
            raise ValueError(
                f"Lease transfer failed: session owner is {session.owner_machine_id}, "
                f"not {from_machine_id}"
            )

        if session.lease_epoch != current_lease_epoch:
            raise ValueError(
                f"Lease transfer failed: current epoch is {session.lease_epoch}, "
                f"not {current_lease_epoch}"
            )

        # Transfer
        old_owner = session.owner_machine_id
        session.owner_machine_id = to_machine_id
        session.lease_epoch += 1

        self._add_event(
            session_id=session_id,
            event_type="session.lease_transferred",
            payload={
                "session_id": session_id,
                "from_machine": from_machine_id,
                "to_machine": to_machine_id,
                "old_epoch": current_lease_epoch,
                "new_epoch": session.lease_epoch,
                "request_id": request_id,
            }
        )

        self._add_audit(
            session_id=session_id,
            action_type="session.lease_transferred",
            actor=from_machine_id,
            details={
                "from_machine": from_machine_id,
                "to_machine": to_machine_id,
                "new_epoch": session.lease_epoch,
                "request_id": request_id,
            }
        )

        self.db.commit()
        self.db.refresh(session)

        logger.info("lease_transferred", session_id=session_id,
                   from_machine=from_machine_id, to_machine=to_machine_id,
                   new_epoch=session.lease_epoch)

        return session

    def record_event(self, session_id: str, event_type: str, payload: dict):
        """Public wrapper for the transactional outbox."""
        self._add_event(session_id, event_type, payload)

    def record_audit(self, session_id: str, action_type: str, actor: str, details: dict):
        """Public wrapper for audit records."""
        self._add_audit(session_id, action_type, actor, details)

    def is_request_processed(self, session_id: str, request_id: Optional[str]) -> bool:
        if not request_id:
            return False
        return self._is_request_processed(session_id, request_id)

    def has_event(
        self, session_id: str, event_type: str, request_id: Optional[str]
    ) -> bool:
        """Return True when a specific event for this request already exists.

        Failed operations also carry the request_id, so callers that retry must
        check for their success event instead of ``is_request_processed``.
        """
        if not request_id:
            return False
        events = (
            self.db.query(Event)
            .filter(
                Event.logical_session_id == session_id,
                Event.event_type == event_type,
            )
            .order_by(Event.sequence.desc())
            .limit(50)
            .all()
        )
        for event in events:
            payload = event.payload if isinstance(event.payload, dict) else {}
            if payload.get("request_id") == request_id:
                return True
        return False

    def mark_request_processed(self, session_id: str, request_id: Optional[str]) -> None:
        # The request_id is stored in the event payload by the caller.
        if request_id:
            self._mark_request_processed(session_id, request_id)

    def _add_event(self, session_id: str, event_type: str, payload: dict):
        """Add event to outbox (transactional)."""
        # Flush pending events so sequential events in one transaction do not
        # reuse the same sequence number.
        self.db.flush()
        # Serialize sequence allocation per session across concurrent writers.
        self.db.query(LogicalSession).filter(
            LogicalSession.id == session_id
        ).with_for_update().first()
        last_event = self.db.query(Event).filter(
            Event.logical_session_id == session_id
        ).order_by(Event.sequence.desc()).first()

        sequence = (last_event.sequence + 1) if last_event else 1

        event = Event(
            event_id=str(uuid.uuid4()),
            logical_session_id=session_id,
            sequence=sequence,
            event_type=event_type,
            payload=payload,  # JSON column handles dict directly
            # ``server_default=now()`` is the transaction start time, so every
            # event recorded in one sync transaction would share a timestamp
            # and the gateway would sort them by random UUID.  Stamp each row
            # when it is recorded to preserve the real order.
            timestamp=datetime.now(timezone.utc),
        )

        self.db.add(event)

    def _add_audit(self, session_id: str, action_type: str, actor: str, details: dict):
        """Add audit record (transactional)."""
        audit = AuditRecord(
            logical_session_id=session_id,
            action_type=action_type,
            actor=actor,
            details=details,  # JSON column handles dict directly
        )

        self.db.add(audit)

    def _is_request_processed(self, session_id: str, request_id: str) -> bool:
        """Check if request_id was already processed (simple implementation)."""
        # Look for event with this request_id in last 100 events
        events = self.db.query(Event).filter(
            Event.logical_session_id == session_id
        ).order_by(Event.sequence.desc()).limit(100).all()

        for event in events:
            # payload is a dict (JSON column auto-decodes, but guard against strings)
            payload = event.payload if isinstance(event.payload, dict) else {}
            if payload.get("request_id") == request_id:
                return True

        return False

    def _mark_request_processed(self, session_id: str, request_id: str):
        """Mark request as processed (event already contains request_id)."""
        pass  # Already recorded in event payload
