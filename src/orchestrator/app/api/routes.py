from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import text, or_, and_
from app.core.config import settings
from app.db.session import SessionLocal, get_db
from app.schemas.core import (
    ProjectUpdate,
    HealthResponse,
    ProjectCreate, ProjectResponse,
    MachineCreate, MachineUpdate, MachineResponse,
    MachineRuntimeUpdate, MachineHelperUpdate, RuntimeStatusResponse,
    SessionCreate, SessionUpdate, SessionResponse, SessionPauseRequest,
    SessionResumeRequest, SessionTransferRequest, SessionActivateRequest,
    DeferredTransferRequest,
    SessionMessageCreate, SessionMessageResponse,
    PermissionResponse, PermissionDecisionRequest,
    FormReplyRequest, SessionSyncResponse,
    SnapshotResponse,
    EventListResponse, EventResponse
)
from app.models.core import (
    AuditRecord,
    DeferredRestore,
    Event,
    LogicalSession,
    Machine,
    Project,
    SessionStatus,
)
from app.models.providers import Provider
from app.services.session_manager import SessionManager
from app.services.runtime_service import (
    RuntimeNotConfiguredError,
    RuntimeService,
    TargetUnavailableError,
)
from app.services.herdr_service import HerdrService, HerdrNotConfiguredError
from app.services.herdr_import import import_panes
from app.services.stream_hub import stream_hub
from app.services.file_service import FileService, FileServiceError
from adapters.base import AdapterError, ConnectionError as AdapterConnectionError
from app.core.logging import get_logger
from datetime import datetime, timezone
from typing import List, Optional
import json
import mimetypes


logger = get_logger(__name__)
router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check(db: Session = Depends(get_db)):
    """Health check endpoint."""
    try:
        # Check database connection
        db.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception as e:
        logger.error("health_check_db_failed", error=str(e))
        db_status = "error"

    return HealthResponse(
        status="ok" if db_status == "connected" else "degraded",
        timestamp=datetime.utcnow(),
        database=db_status
    )


async def _ensure_project_dirs(db: Session, project: Project) -> None:
    """Best-effort: create the project folder on every helper-enabled machine."""
    if not project.working_dir:
        return
    for machine in db.query(Machine).all():
        if not machine.helper_configured:
            continue
        try:
            client = HerdrService(db).get_client(machine.id)
            client.timeout = 5
            await client.ensure_dir(project.working_dir)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "project_dir_ensure_failed",
                project_id=project.id,
                machine_id=machine.id,
                path=project.working_dir,
                error=str(exc),
            )


# Projects
@router.post("/projects", response_model=ProjectResponse, status_code=201)
async def create_project(project: ProjectCreate, db: Session = Depends(get_db)):
    """Create a new project."""
    existing = db.query(Project).filter(Project.id == project.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Project {project.id} already exists")

    db_project = Project(
        id=project.id,
        name=project.name,
        repo_url=project.repo_url,
        default_branch=project.default_branch,
        working_dir_policy=project.working_dir_policy,
        working_dir=project.working_dir,
        allowed_tools=project.allowed_tools,  # JSON column handles dict directly
        instructions=project.instructions,
    )

    db.add(db_project)
    db.commit()
    db.refresh(db_project)

    logger.info("project_created", project_id=db_project.id, name=db_project.name)
    await _ensure_project_dirs(db, db_project)

    return db_project


@router.get("/projects", response_model=List[ProjectResponse])
async def list_projects(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """List all projects."""
    projects = db.query(Project).order_by(Project.created_at.desc()).limit(limit).offset(offset).all()
    return projects


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(project_id: str, db: Session = Depends(get_db)):
    """Get project by ID."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found")
    return project


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    update: ProjectUpdate,
    db: Session = Depends(get_db),
):
    """Update project metadata or its working directory."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found")
    old_working_dir = project.working_dir
    for field, value in update.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    if project.working_dir and project.working_dir != old_working_dir:
        await _ensure_project_dirs(db, project)
    return project


# Machines
@router.post("/machines", response_model=MachineResponse, status_code=201)
async def create_machine(machine: MachineCreate, db: Session = Depends(get_db)):
    """Register a new machine."""
    existing = db.query(Machine).filter(Machine.id == machine.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Machine {machine.id} already exists")

    db_machine = Machine(
        id=machine.id,
        name=machine.name,
        platform=machine.platform,
        capabilities=machine.capabilities,  # JSON column handles dict directly
        online_status=True,
        last_seen_at=datetime.utcnow(),
    )

    db.add(db_machine)
    db.commit()
    db.refresh(db_machine)

    logger.info("machine_created", machine_id=db_machine.id, name=db_machine.name)

    return db_machine


@router.get("/machines", response_model=List[MachineResponse])
async def list_machines(
    online_only: bool = Query(False),
    db: Session = Depends(get_db)
):
    """List all machines."""
    query = db.query(Machine)
    if online_only:
        query = query.filter(Machine.online_status == True)
    machines = query.order_by(Machine.created_at.desc()).all()
    return machines


@router.get("/machines/{machine_id}", response_model=MachineResponse)
async def get_machine(
    machine_id: str,
    db: Session = Depends(get_db)
):
    """Get machine by ID."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    return machine


@router.patch("/machines/{machine_id}", response_model=MachineResponse)
async def update_machine(
    machine_id: str,
    update: MachineUpdate,
    db: Session = Depends(get_db)
):
    """Update machine status."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")

    if update.online_status is not None:
        machine.online_status = update.online_status
    if update.last_seen_at is not None:
        machine.last_seen_at = update.last_seen_at

    db.commit()
    db.refresh(machine)

    return machine


@router.put("/machines/{machine_id}/runtime", response_model=MachineResponse)
async def configure_machine_runtime(
    machine_id: str,
    update: MachineRuntimeUpdate,
    db: Session = Depends(get_db)
):
    """Configure the OpenCode HTTP API endpoint for a machine.

    The password is written to the credential store and never echoed back.
    """
    service = RuntimeService(db)
    try:
        return service.configure_machine(
            machine_id=machine_id,
            api_url=update.api_url,
            password=update.password,
            credential_type=update.credential_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.put("/machines/{machine_id}/helper", response_model=MachineResponse)
async def configure_machine_helper(
    machine_id: str,
    update: MachineHelperUpdate,
    db: Session = Depends(get_db),
):
    """Configure the machine-side helper used for Herdr panes and folders."""
    try:
        return RuntimeService(db).configure_helper(
            machine_id=machine_id,
            api_url=update.api_url,
            token=update.token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/machines/{machine_id}/runtime/status", response_model=RuntimeStatusResponse)
async def machine_runtime_status(
    machine_id: str,
    db: Session = Depends(get_db)
):
    """Check that the machine runtime endpoint is reachable and authenticated."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")

    status = await RuntimeService(db).validate_machine(machine_id)
    return RuntimeStatusResponse(**status)


@router.get("/machines/{machine_id}/models")
async def list_machine_models(
    machine_id: str,
    db: Session = Depends(get_db)
):
    """List models available on the machine runtime."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    try:
        adapter = RuntimeService(db).get_adapter(machine_id)
        models = await adapter.list_model_details()
        providers = await adapter.list_providers()
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime models failed: {exc}")

    _sync_providers(db, providers)
    provider_names = {p["id"]: p["name"] for p in providers if p.get("id")}

    return [
        {
            "id": model.get("id"),
            "name": model.get("name") or model.get("id"),
            "provider_id": model.get("providerID"),
            "provider_name": provider_names.get(model.get("providerID"), model.get("providerID")),
            "family": model.get("family"),
            "cost": model.get("cost"),
            "limit": model.get("limit"),
            "status": model.get("status"),
        }
        for model in models
        if model.get("id") and model.get("enabled") is not False and model.get("status") != "deprecated"
    ]




def _mark_session_failed(db: Session, session: LogicalSession, error: str) -> None:
    old_status = session.status
    session.status = SessionStatus.FAILED
    manager = SessionManager(db)
    manager.record_event(
        session.id,
        "session.status_changed",
        {
            "session_id": session.id,
            "old_status": old_status.value,
            "new_status": SessionStatus.FAILED.value,
            "reason": "runtime_start_failed",
            "error": error,
        },
    )
    manager.record_audit(
        session.id,
        "session.failed",
        session.owner_machine_id,
        {"error": error},
    )
    db.commit()


# Sessions
@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def create_session(session: SessionCreate, db: Session = Depends(get_db)):
    """Create a new logical session."""
    # Validate project exists
    project = db.query(Project).filter(Project.id == session.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail=f"Project {session.project_id} not found")

    # Validate machine exists
    machine = db.query(Machine).filter(Machine.id == session.owner_machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {session.owner_machine_id} not found")

    # Check for duplicate
    existing = db.query(LogicalSession).filter(LogicalSession.id == session.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Session {session.id} already exists")

    session_manager = SessionManager(db)
    db_session = session_manager.create_session(session)

    if session.start_runtime:
        runtime = RuntimeService(db)
        try:
            db_session = await runtime.start_runtime(
                db_session, initial_prompt=session.initial_prompt
            )
        except RuntimeNotConfiguredError as exc:
            _mark_session_failed(db, db_session, str(exc))
            raise HTTPException(status_code=409, detail=str(exc))
        except (AdapterError, AdapterConnectionError) as exc:
            _mark_session_failed(db, db_session, str(exc))
            logger.error("runtime_start_failed", session_id=db_session.id, error=str(exc))
            raise HTTPException(status_code=502, detail=f"Runtime start failed: {exc}")

    return db_session


@router.get("/sessions", response_model=List[SessionResponse])
async def list_sessions(
    project_id: Optional[str] = Query(None),
    status: Optional[SessionStatus] = Query(None),
    owner_machine_id: Optional[str] = Query(None),
    include_archived: bool = Query(False),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """List sessions with filters."""
    session_manager = SessionManager(db)
    sessions = session_manager.list_sessions(
        project_id=project_id,
        status=status,
        owner_machine_id=owner_machine_id,
        include_archived=include_archived,
        limit=limit,
        offset=offset
    )
    return sessions


@router.get(
    "/sessions/by-runtime/{runtime_session_id}",
    response_model=SessionResponse,
)
async def get_session_by_runtime(
    runtime_session_id: str, db: Session = Depends(get_db)
):
    """Look up the logical session that owns an OpenCode runtime session."""
    session = (
        db.query(LogicalSession)
        .filter(LogicalSession.runtime_session_id == runtime_session_id)
        .order_by(
            LogicalSession.archived_at.isnot(None),
            LogicalSession.updated_at.desc(),
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"Runtime session {runtime_session_id} is not registered in Herdr",
        )
    return session


@router.get("/sessions/by-pane/{pane_id}", response_model=SessionResponse)
async def get_session_by_pane(
    pane_id: str,
    machine_id: Optional[str] = Query(
        None, description="Scope to a machine; pane ids are only unique per Herdr session"
    ),
    db: Session = Depends(get_db),
):
    """Look up the logical session currently bound to a Herdr pane."""
    query = db.query(LogicalSession).filter(
        LogicalSession.herdr_pane_id == pane_id,
        LogicalSession.archived_at.is_(None),
    )
    if machine_id:
        query = query.filter(LogicalSession.herdr_machine_id == machine_id)
    session = query.order_by(LogicalSession.updated_at.desc()).first()
    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"Pane {pane_id} is not bound to a Herdr session",
        )
    return session


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, db: Session = Depends(get_db)):
    """Get session by ID."""
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return session


@router.post("/sessions/{session_id}/archive", response_model=SessionResponse)
async def archive_session(session_id: str, db: Session = Depends(get_db)):
    """Snapshot a session and detach it from its machine.

    The snapshot is the history entry; the live runtime binding is removed so
    the session can later be restored on any machine.
    """
    from app.services.snapshot_service import SnapshotError, SnapshotService

    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if session.archived_at is not None:
        return session

    try:
        await SnapshotService(db).archive(session, actor="api")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (RuntimeNotConfiguredError, AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    db.refresh(session)
    return session


@router.post("/sessions/{session_id}/unarchive", response_model=SessionResponse)
async def unarchive_session(session_id: str, db: Session = Depends(get_db)):
    """Restore an archived session."""
    try:
        return SessionManager(db).unarchive_session(session_id, actor="api")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/sessions/{session_id}", response_model=SessionResponse)
async def update_session(session_id: str, updates: SessionUpdate, db: Session = Depends(get_db)):
    """Update session fields."""
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    # Update fields if provided
    update_data = updates.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if hasattr(session, field):
            setattr(session, field, value)

    db.commit()
    db.refresh(session)
    return session


@router.post("/sessions/{session_id}/pause", response_model=SessionResponse)
async def pause_session(
    session_id: str,
    request: SessionPauseRequest,
    db: Session = Depends(get_db)
):
    """Pause a session.

    With a runtime session this interrupts the active generation; otherwise only
    the logical state is changed.
    """
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    if session.runtime_session_id:
        try:
            return await RuntimeService(db).pause(
                session, actor="api", request_id=request.request_id
            )
        except RuntimeNotConfiguredError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except (AdapterError, AdapterConnectionError) as exc:
            logger.error("runtime_pause_failed", session_id=session_id, error=str(exc))
            raise HTTPException(status_code=502, detail=f"Runtime pause failed: {exc}")

    try:
        return session_manager.pause_session(
            session_id=session_id,
            request=request,
            actor="api"  # TODO: get from auth context
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sessions/{session_id}/resume", response_model=SessionResponse)
async def resume_session(
    session_id: str,
    request: SessionResumeRequest,
    db: Session = Depends(get_db)
):
    """Resume a paused session."""
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    if session.runtime_session_id:
        try:
            return await RuntimeService(db).resume(
                session, actor="api", request_id=request.request_id
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    try:
        session = session_manager.resume_session(
            session_id=session_id,
            request=request,
            actor="api"  # TODO: get from auth context
        )
        return session
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sessions/{session_id}/activate", response_model=SessionResponse)
async def activate_session(
    session_id: str,
    request: SessionActivateRequest,
    db: Session = Depends(get_db),
):
    """Reopen a finished session, transferring its history to another machine if requested."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    try:
        return await RuntimeService(db).activate(
            session,
            target_machine_id=request.target_machine_id,
            actor="api",
            request_id=request.request_id,
        )
    except TargetUnavailableError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "target_unreachable",
                "message": str(exc),
                "target_machine_id": exc.machine_id,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Session activate failed: {exc}")


@router.post("/sessions/{session_id}/complete", response_model=SessionResponse)
async def complete_session(
    session_id: str,
    request: SessionPauseRequest,
    db: Session = Depends(get_db)
):
    """Mark a session as completed (explicit user decision)."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    try:
        return await RuntimeService(db).complete(
            session, actor="api", request_id=request.request_id
        )
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime complete failed: {exc}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sessions/{session_id}/stop", response_model=SessionResponse)
async def stop_session(
    session_id: str,
    request: SessionPauseRequest,
    db: Session = Depends(get_db)
):
    """Stop a session and interrupt the runtime generation."""
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    if session.runtime_session_id:
        try:
            return await RuntimeService(db).stop(
                session, actor="api", request_id=request.request_id
            )
        except RuntimeNotConfiguredError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except (AdapterError, AdapterConnectionError) as exc:
            logger.error("runtime_stop_failed", session_id=session_id, error=str(exc))
            raise HTTPException(status_code=502, detail=f"Runtime stop failed: {exc}")

    session.status = SessionStatus.CANCELLED
    session.completed_at = datetime.utcnow()
    db.commit()
    db.refresh(session)
    return session


@router.post("/sessions/{session_id}/heartbeat")
async def session_heartbeat(
    session_id: str,
    machine_id: str = Query(...),
    lease_epoch: int = Query(...),
    db: Session = Depends(get_db)
):
    """Update session heartbeat."""
    session_manager = SessionManager(db)

    try:
        accepted = session_manager.update_heartbeat(
            session_id=session_id,
            machine_id=machine_id,
            lease_epoch=lease_epoch
        )

        if not accepted:
            raise HTTPException(
                status_code=409,
                detail=f"Lease rejected: stale epoch or wrong owner"
            )

        return {"status": "ok"}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/sessions/{session_id}/transfer", response_model=SessionResponse)
async def transfer_session(
    session_id: str,
    request: SessionTransferRequest,
    db: Session = Depends(get_db)
):
    """Transfer session lease to another machine."""
    session_manager = SessionManager(db)
    session = session_manager.get_session(session_id)

    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    try:
        if request.transfer_runtime:
            return await RuntimeService(db).transfer_runtime(
                session=session,
                target_machine_id=request.target_machine_id,
                actor="api",
                working_dir=request.working_dir,
                request_id=request.request_id,
            )

        transferred = session_manager.transfer_lease(
            session_id=session_id,
            from_machine_id=session.owner_machine_id,
            to_machine_id=request.target_machine_id,
            current_lease_epoch=session.lease_epoch
        )
        return transferred
    except TargetUnavailableError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "target_unreachable",
                "message": str(exc),
                "target_machine_id": exc.machine_id,
            },
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        logger.error("runtime_transfer_failed", session_id=session_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"Runtime transfer failed: {exc}")


def _deferred_dict(intent: DeferredRestore) -> dict:
    return {
        "id": intent.id,
        "logical_session_id": intent.logical_session_id,
        "snapshot_id": intent.snapshot_id,
        "target_machine_id": intent.target_machine_id,
        "target_dir": intent.target_dir,
        "state": intent.state,
        "auto_restore": bool(intent.auto_restore),
        "attempts": intent.attempts,
        "last_error": intent.last_error,
        "created_at": intent.created_at.isoformat() if intent.created_at else None,
        "completed_at": intent.completed_at.isoformat() if intent.completed_at else None,
    }


@router.post("/sessions/{session_id}/deferred-transfer")
async def deferred_transfer(
    session_id: str,
    request: DeferredTransferRequest,
    db: Session = Depends(get_db),
):
    """Snapshot the session and restore it when the target machine appears."""
    from app.services.snapshot_service import SnapshotService

    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if session.archived_at is not None:
        raise HTTPException(status_code=409, detail="Session is already archived")

    try:
        snapshot, intent = await SnapshotService(db).archive(
            session,
            actor="api",
            deferred_target_machine_id=request.target_machine_id,
            target_dir=request.working_dir,
            auto_restore=request.auto_restore,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (RuntimeNotConfiguredError, AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if intent is None:
        raise HTTPException(status_code=500, detail="Deferred restore was not created")
    db.refresh(session)
    return {
        "session": SessionResponse.model_validate(session).model_dump(),
        "deferred_restore": _deferred_dict(intent),
        "snapshot_id": snapshot.id,
    }


@router.get("/sessions/{session_id}/deferred-restore")
async def get_deferred_restore(session_id: str, db: Session = Depends(get_db)):
    """Return the current deferred restore intent for a session."""
    intent = (
        db.query(DeferredRestore)
        .filter(DeferredRestore.logical_session_id == session_id)
        .order_by(DeferredRestore.created_at.desc())
        .first()
    )
    if not intent:
        raise HTTPException(status_code=404, detail="No deferred restore")
    return _deferred_dict(intent)


@router.post("/sessions/{session_id}/deferred-restore/cancel")
async def cancel_deferred_restore(session_id: str, db: Session = Depends(get_db)):
    """Cancel a pending deferred restore."""
    intent = (
        db.query(DeferredRestore)
        .filter(
            DeferredRestore.logical_session_id == session_id,
            DeferredRestore.state.in_(("pending", "failed", "ready")),
        )
        .order_by(DeferredRestore.created_at.desc())
        .first()
    )
    if not intent:
        raise HTTPException(status_code=404, detail="No active deferred restore")
    intent.state = "cancelled"
    intent.cancelled_at = datetime.now(timezone.utc)
    SessionManager(db).record_event(
        session_id,
        "session.deferred_restore_cancelled",
        {"session_id": session_id, "intent_id": intent.id},
    )
    db.commit()
    return _deferred_dict(intent)


@router.post("/sessions/{session_id}/deferred-restore/retry")
async def retry_deferred_restore(session_id: str, db: Session = Depends(get_db)):
    """Make a failed/pending deferred restore due immediately."""
    intent = (
        db.query(DeferredRestore)
        .filter(
            DeferredRestore.logical_session_id == session_id,
            DeferredRestore.state.in_(("pending", "failed", "ready")),
        )
        .order_by(DeferredRestore.created_at.desc())
        .first()
    )
    if not intent:
        raise HTTPException(status_code=404, detail="No active deferred restore")
    intent.state = "pending"
    intent.next_attempt_at = datetime.now(timezone.utc)
    intent.last_error = None
    db.commit()
    return _deferred_dict(intent)


def _sync_providers(db: Session, providers: list[dict]) -> None:
    for provider in providers:
        if not provider.get("id"):
            continue
        row = db.query(Provider).filter(Provider.id == provider["id"]).first()
        auth_method = "oauth" if provider.get("integration_id") == "opencode" else "api_key"
        if not row:
            row = Provider(
                id=provider["id"],
                name=provider.get("name") or provider["id"],
                display_name=provider.get("name") or provider["id"],
                auth_method=auth_method,
            )
            db.add(row)
        else:
            row.name = provider.get("name") or row.name
            row.display_name = provider.get("name") or row.display_name
            row.auth_method = auth_method
    db.commit()


@router.get("/machines/{machine_id}/providers")
async def list_machine_providers(
    machine_id: str,
    db: Session = Depends(get_db)
):
    """List runtime providers and mirror their metadata into the registry."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    try:
        adapter = RuntimeService(db).get_adapter(machine_id)
        providers = await adapter.list_providers()
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime providers failed: {exc}")

    _sync_providers(db, providers)
    return providers


@router.get("/machines/{machine_id}/auth")
async def list_machine_auth(
    machine_id: str,
    db: Session = Depends(get_db)
):
    """List runtime credential metadata without secrets."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    try:
        adapter = RuntimeService(db).get_adapter(machine_id)
        return await adapter.list_credentials()
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime auth failed: {exc}")


@router.post("/machines/{machine_id}/auth/{credential_id}/activate")
async def activate_machine_credential(
    machine_id: str,
    credential_id: str,
    db: Session = Depends(get_db)
):
    """Explicitly activate an OpenCode credential (e.g. Go subscription)."""
    machine = db.query(Machine).filter(Machine.id == machine_id).first()
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    try:
        adapter = RuntimeService(db).get_adapter(machine_id)
        await adapter.activate_credential(credential_id)
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Credential activation failed: {exc}")

    db.add(
        AuditRecord(
            logical_session_id=None,
            action_type="machine.credential_activated",
            actor="api",
            details={"machine_id": machine_id, "credential_id": credential_id},
        )
    )
    db.commit()
    return {"status": "ok", "machine_id": machine_id, "credential_id": credential_id}


@router.post("/import/panes")
async def import_existing_panes(db: Session = Depends(get_db)):
    """Import existing Herdr panes running OpenCode into logical sessions."""
    try:
        return await import_panes(db)
    except Exception as exc:  # noqa: BLE001
        logger.error("pane_import_failed", error=str(exc), exc_info=True)
        raise HTTPException(status_code=502, detail=f"Pane import failed: {exc}")


@router.get("/machines/{machine_id}/herdr/panes")
async def list_machine_herdr_panes(
    machine_id: str,
    db: Session = Depends(get_db),
):
    """List live panes from the machine's Herdr server."""
    try:
        return await HerdrService(db).panes(machine_id)
    except HerdrNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Herdr panes failed: {exc}")


@router.get("/machines/{machine_id}/herdr/panes/{pane_id}/output")
async def read_machine_herdr_pane(
    machine_id: str,
    pane_id: str,
    lines: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Read output from a live Herdr pane."""
    try:
        return await HerdrService(db).get_client(machine_id).output(pane_id, lines)
    except HerdrNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Herdr pane output failed: {exc}")


@router.post("/machines/{machine_id}/herdr/panes/{pane_id}/send")
async def send_machine_herdr_pane(
    machine_id: str,
    pane_id: str,
    request: dict,
    db: Session = Depends(get_db),
):
    """Send text/prompt to a live Herdr pane."""
    text = str(request.get("text") or "")
    if not text:
        raise HTTPException(status_code=400, detail="text is required")
    try:
        return await HerdrService(db).get_client(machine_id).send(pane_id, text)
    except HerdrNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Herdr pane send failed: {exc}")


@router.post("/sessions/{session_id}/herdr/open")
async def open_session_herdr_pane(
    session_id: str,
    db: Session = Depends(get_db),
):
    """Create (or return) the Herdr pane bound to a logical session."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    try:
        return await HerdrService(db).open_session_pane(session)
    except HerdrNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Herdr pane open failed: {exc}")


# Session runtime operations
@router.post("/sessions/{session_id}/messages", response_model=SessionMessageResponse, status_code=201)
async def send_session_message(
    session_id: str,
    request: SessionMessageCreate,
    db: Session = Depends(get_db)
):
    """Send a message to the session runtime and record it locally."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if not session.runtime_session_id:
        raise HTTPException(status_code=409, detail="Session has no runtime session")

    try:
        return await RuntimeService(db).send_message(
            session,
            text=request.text,
            actor=request.actor or "api",
            request_id=request.request_id,
        )
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        logger.error("runtime_send_failed", session_id=session_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"Runtime send failed: {exc}")


def _emit_file_ready(db: Session, session, staged: dict) -> None:
    SessionManager(db).record_event(
        session.id,
        "session.file_ready",
        {
            "session_id": session.id,
            "token": staged["token"],
            "name": staged["name"],
            "size": staged["size"],
            "caption": staged["caption"],
        },
    )
    db.commit()
    logger.info(
        "outbox_file_staged",
        session_id=session.id,
        name=staged["name"],
        size=staged["size"],
    )


@router.post("/sessions/{session_id}/files")
async def upload_session_file(
    session_id: str,
    request: Request,
    name: str = Query("file"),
    db: Session = Depends(get_db),
):
    """Accept an inbound owner file for a session.

    The gateway sends the raw bytes with the file name in the query string, so
    the gateway does not need a multipart dependency.  Files for sessions on
    another machine are pushed to that machine's helper so the agent can read
    them locally.
    """
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Файл пустой.")

    limit = settings.files_max_inbox_mb * 1024 * 1024
    if len(data) > limit:
        raise HTTPException(
            status_code=400, detail=f"Файл больше {settings.files_max_inbox_mb} МБ."
        )

    local = (
        not settings.files_local_machine_id
        or session.owner_machine_id == settings.files_local_machine_id
    )
    if local:
        try:
            result = FileService().save_inbox(session, name, data)
        except FileServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    else:
        try:
            client = HerdrService(db).get_client(session.owner_machine_id)
            result = await client.write_inbox(session.id, name, data)
        except HerdrNotConfiguredError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "remote_inbox_failed",
                session_id=session_id,
                machine_id=session.owner_machine_id,
                error=str(exc),
            )
            raise HTTPException(
                status_code=502, detail=f"Не удалось доставить файл: {exc}"
            )

    logger.info(
        "inbox_file_saved",
        session_id=session_id,
        name=result["name"],
        size=result["size"],
        local=local,
    )
    return result


@router.get("/runtime/{runtime_session_id}/info")
async def runtime_session_info(
    runtime_session_id: str,
    db: Session = Depends(get_db),
):
    """Session facts the send_document plugin needs to validate a local path."""
    session = (
        db.query(LogicalSession)
        .filter(LogicalSession.runtime_session_id == runtime_session_id)
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"Runtime session {runtime_session_id} not found",
        )
    local = (
        not settings.files_local_machine_id
        or session.owner_machine_id == settings.files_local_machine_id
    )
    return {
        "session_id": session.id,
        "owner_machine_id": session.owner_machine_id,
        "working_dir": session.working_dir,
        "local": local,
    }


@router.post("/runtime/{runtime_session_id}/files/upload")
async def upload_outbound_file(
    runtime_session_id: str,
    request: Request,
    name: str = Query("file"),
    caption: str = Query(""),
    db: Session = Depends(get_db),
):
    """Stage bytes read by the plugin on the session machine.

    Works for both local and remote machines: the plugin validates the source
    path against the session working dir and uploads the bytes.
    """
    session = (
        db.query(LogicalSession)
        .filter(LogicalSession.runtime_session_id == runtime_session_id)
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"Runtime session {runtime_session_id} not found",
        )
    data = await request.body()
    try:
        staged = FileService().stage_outbound_bytes(session, name, caption, data)
    except FileServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _emit_file_ready(db, session, staged)
    return {"ok": True, **staged}


@router.post("/runtime/{runtime_session_id}/files")
async def request_outbound_file(
    runtime_session_id: str,
    request: dict,
    db: Session = Depends(get_db),
):
    """Stage a session file by path (kept for callers on the orchestrator host)."""
    session = (
        db.query(LogicalSession)
        .filter(LogicalSession.runtime_session_id == runtime_session_id)
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=404,
            detail=f"Runtime session {runtime_session_id} not found",
        )
    path = str(request.get("path") or "")
    caption = request.get("caption")
    try:
        staged = FileService().stage_outbound(
            session, path, caption if isinstance(caption, str) else None
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    _emit_file_ready(db, session, staged)
    return {"ok": True, **staged}


@router.get("/files/{token}")
async def download_staged_file(token: str):
    """One-time-ish download of a staged outbound file."""
    try:
        path, name = FileService().open_outbound(token)
    except FileServiceError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return FileResponse(path, filename=name, media_type=media_type)


@router.get("/sessions/{session_id}/messages", response_model=List[SessionMessageResponse])
async def list_session_messages(
    session_id: str,
    limit: int = Query(20, ge=1, le=200),
    refresh: bool = Query(True),
    db: Session = Depends(get_db)
):
    """List messages, optionally refreshing them from the runtime first."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    service = RuntimeService(
        db, adapter_timeout=settings.runtime_read_timeout_seconds
    )
    if refresh and session.runtime_session_id:
        try:
            await service.sync_session(session)
        except (RuntimeNotConfiguredError, AdapterError, AdapterConnectionError) as exc:
            logger.warning("message_refresh_failed", session_id=session_id, error=str(exc))

    return service.local_messages(session_id, limit=limit)


@router.post("/sessions/{session_id}/sync", response_model=SessionSyncResponse)
async def sync_session(
    session_id: str,
    db: Session = Depends(get_db)
):
    """Force a runtime sync and return counters."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if not session.runtime_session_id:
        raise HTTPException(status_code=409, detail="Session has no runtime session")

    try:
        result = await RuntimeService(
            db, adapter_timeout=settings.runtime_sync_timeout_seconds
        ).sync_session(session)
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime sync failed: {exc}")

    db.refresh(session)
    return SessionSyncResponse(status=session.status, **result)


@router.get("/sessions/{session_id}/permissions", response_model=List[PermissionResponse])
async def list_session_permissions(
    session_id: str,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """List permission requests known for a session."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return RuntimeService(db).list_permission_requests(session_id, status=status)


@router.post(
    "/sessions/{session_id}/permissions/{permission_id}",
    response_model=PermissionResponse,
)
async def decide_session_permission(
    session_id: str,
    permission_id: str,
    request: PermissionDecisionRequest,
    db: Session = Depends(get_db)
):
    """Approve or deny a pending runtime permission."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    try:
        return await RuntimeService(db).decide_permission(
            session,
            permission_id=permission_id,
            approved=request.approved,
            always=request.always,
            actor=request.actor or "api",
            request_id=request.request_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        logger.error(
            "runtime_permission_failed",
            session_id=session_id,
            permission_id=permission_id,
            error=str(exc),
        )
        raise HTTPException(status_code=502, detail=f"Runtime permission failed: {exc}")


@router.get("/permissions/{permission_id}", response_model=PermissionResponse)
async def get_permission_by_runtime_id(
    permission_id: str,
    db: Session = Depends(get_db)
):
    """Return a permission request by its runtime ID."""
    from app.models.core import PermissionRequest

    record = (
        db.query(PermissionRequest)
        .filter(PermissionRequest.runtime_permission_id == permission_id)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail=f"Permission {permission_id} not found")
    return record


@router.post("/permissions/{permission_id}", response_model=PermissionResponse)
async def decide_permission_by_runtime_id(
    permission_id: str,
    request: PermissionDecisionRequest,
    db: Session = Depends(get_db)
):
    """Approve or deny a permission by its runtime ID (used by callback buttons)."""
    from app.models.core import PermissionRequest

    record = (
        db.query(PermissionRequest)
        .filter(PermissionRequest.runtime_permission_id == permission_id)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail=f"Permission {permission_id} not found")

    session = SessionManager(db).get_session(record.logical_session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        return await RuntimeService(db).decide_permission(
            session,
            permission_id=permission_id,
            approved=request.approved,
            always=request.always,
            actor=request.actor or "api",
            request_id=request.request_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime permission failed: {exc}")


@router.get("/sessions/{session_id}/forms")
async def list_session_forms(
    session_id: str,
    best_effort: bool = Query(False),
    db: Session = Depends(get_db)
):
    """List pending agent forms (questions).

    ``best_effort`` is for read-only cards: an unreachable runtime returns an
    empty list instead of a 502 that the gateway would retry for another 15s.
    """
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    try:
        return await RuntimeService(
            db, adapter_timeout=settings.runtime_read_timeout_seconds
        ).list_forms(session)
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        if best_effort:
            logger.warning(
                "forms_unavailable", session_id=session_id, error=str(exc)
            )
            return []
        raise HTTPException(status_code=502, detail=f"Runtime forms failed: {exc}")


@router.post("/sessions/{session_id}/forms/{form_id}")
async def reply_session_form(
    session_id: str,
    form_id: str,
    request: FormReplyRequest,
    db: Session = Depends(get_db)
):
    """Reply to a pending agent form."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    try:
        await RuntimeService(db).reply_form(
            session, form_id=form_id, answer=request.answer, actor="api"
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RuntimeNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (AdapterError, AdapterConnectionError) as exc:
        raise HTTPException(status_code=502, detail=f"Runtime form reply failed: {exc}")
    return {"status": "ok"}


@router.get("/sessions/{session_id}/diff")
async def get_session_diff(
    session_id: str,
    db: Session = Depends(get_db)
):
    """Return the runtime diff for the session."""
    session = SessionManager(db).get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if not session.runtime_session_id:
        raise HTTPException(status_code=409, detail="Session has no runtime session")
    adapter = RuntimeService(db).get_adapter(session.owner_machine_id)
    return await adapter.get_diff(session.runtime_session_id)


# Reconnect snapshot
@router.get("/snapshot", response_model=SnapshotResponse)
async def get_snapshot(db: Session = Depends(get_db)):
    """Return active sessions and pending permissions for gateway reconnect."""
    active_statuses = [
        SessionStatus.READY,
        SessionStatus.RUNNING,
        SessionStatus.WAITING_USER,
        SessionStatus.WAITING_PERMISSION,
        SessionStatus.PAUSED,
    ]
    sessions = (
        db.query(LogicalSession)
        .filter(LogicalSession.status.in_(active_statuses))
        .order_by(LogicalSession.created_at.desc())
        .all()
    )
    from app.models.core import PermissionRequest
    from app.schemas.core import PermissionResponse

    permissions = (
        db.query(PermissionRequest)
        .filter(PermissionRequest.status == "pending")
        .order_by(PermissionRequest.id.desc())
        .all()
    )
    return SnapshotResponse(
        generated_at=datetime.utcnow(),
        sessions=[SessionResponse.model_validate(s) for s in sessions],
        permissions=[PermissionResponse.model_validate(p) for p in permissions],
    )


# Events
@router.get("/events", response_model=EventListResponse)
async def get_all_events(
    cursor: Optional[str] = Query(None, description="Timestamp cursor for pagination"),
    cursor_event_id: Optional[str] = Query(None, description="Event ID tie-breaker"),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """Get all events across all sessions with cursor-based pagination.

    Used by Telegram Gateway for event polling.
    Cursor is ISO timestamp of last seen event.
    """
    query = db.query(Event)

    # Apply cursor filter if provided
    if cursor:
        try:
            from datetime import datetime
            cursor_time = datetime.fromisoformat(cursor.replace('Z', '+00:00'))
            if cursor_event_id:
                query = query.filter(
                    or_(
                        Event.timestamp > cursor_time,
                        and_(
                            Event.timestamp == cursor_time,
                            Event.event_id > cursor_event_id,
                        ),
                    )
                )
            else:
                query = query.filter(Event.timestamp >= cursor_time)
        except (ValueError, AttributeError) as e:
            logger.warning("invalid_cursor", cursor=cursor, error=str(e))
            # Continue without cursor filter

    # UUID is a stable tie-breaker for events sharing a timestamp.
    events = query.order_by(Event.timestamp.asc(), Event.event_id.asc()).limit(limit).all()

    # Parse JSON payloads if stored as strings
    event_responses = []
    for event in events:
        payload = event.payload
        if isinstance(payload, str):
            import json
            payload = json.loads(payload)

        event_responses.append(EventResponse(
            event_id=event.event_id,
            logical_session_id=event.logical_session_id,
            sequence=event.sequence,
            event_type=event.event_type,
            payload=payload,
            timestamp=event.timestamp
        ))

    # Return timestamp of last event as cursor for next poll
    next_cursor_str = events[-1].timestamp.isoformat() if events else None

    return EventListResponse(events=event_responses, cursor=next_cursor_str)


@router.get("/sessions/{session_id}/events", response_model=EventListResponse)
async def get_session_events(
    session_id: str,
    cursor: Optional[int] = Query(None, description="Start from sequence number"),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """Get session events with cursor-based pagination."""
    query = db.query(Event).filter(Event.logical_session_id == session_id)

    if cursor is not None:
        query = query.filter(Event.sequence > cursor)

    events = query.order_by(Event.sequence.asc()).limit(limit).all()

    # Parse JSON payloads if stored as strings
    event_responses = []
    for event in events:
        # Handle payload as string or dict
        payload = event.payload
        if isinstance(payload, str):
            import json
            payload = json.loads(payload)

        event_responses.append(EventResponse(
            event_id=event.event_id,
            logical_session_id=event.logical_session_id,
            sequence=event.sequence,
            event_type=event.event_type,
            payload=payload,
            timestamp=event.timestamp
        ))

    next_cursor = events[-1].sequence if events else None

    return EventListResponse(events=event_responses, cursor=next_cursor)


@router.get("/sessions/{session_id}/stream")
async def stream_session(session_id: str):
    """Stream normalized OpenCode events for one logical session (SSE)."""
    db = SessionLocal()
    try:
        session = (
            db.query(LogicalSession)
            .filter(LogicalSession.id == session_id)
            .first()
        )
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        machine_id = session.owner_machine_id
        runtime_session_id = session.runtime_session_id
    finally:
        db.close()

    async def event_generator():
        async for event in stream_hub.subscribe(
            machine_id, session_id, runtime_session_id
        ):
            if event is None:
                yield ": keepalive\n\n"
                continue
            yield (
                f"event: {event.get('type', 'message')}\n"
                f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

