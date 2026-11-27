"""Tests for deferred restore: archive now, restore when the target appears."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import routes
from app.core.config import settings
from app.db.session import Base
from app.jobs import deferred_restore as job
from app.models.core import (
    DeferredRestore,
    Event,
    LogicalSession,
    Machine,
    Project,
    SessionSnapshot,
    SessionStatus,
)
from app.services.session_manager import SessionManager
from app.services.snapshot_service import SnapshotError, SnapshotService


class FakeAdapter:
    def __init__(self):
        self.messages = [
            {"id": "msg_u1", "type": "user", "text": "hello"},
            {
                "id": "msg_a1",
                "type": "assistant",
                "content": [{"type": "text", "text": "hi"}],
                "time": {"completed": 1},
            },
        ]

    async def get_session(self, session_id):
        return {"time": {"idle": 1}}

    async def list_messages(self, session_id, limit=50, order="desc", cursor=None):
        return self.messages

    async def list_permissions(self, session_id):
        return []

    async def list_forms(self, session_id):
        return []

    async def export_session(self, session_id):
        return {
            "info": {"id": session_id},
            "messages": [{"id": "msg_1", "type": "user", "text": "hello"}],
        }

    async def list_model_details(self):
        return [{"id": "model-1", "providerID": "prov-1", "enabled": True}]

    async def import_session(self, data, project_dir):
        return "ses_imported"


class FakeHerdr:
    def __init__(self):
        self.opened = []

    async def git_status(self, machine_id, path):
        return {
            "dirty": False,
            "changed_files": [],
            "head": "abc123",
            "branch": "main",
        }

    def get_client(self, machine_id):
        return self

    async def panes(self):
        return {"panes": []}

    async def ensure_dir(self, machine_id, path):
        return path

    async def open_session_pane(self, session):
        session.herdr_pane_id = "w1:p1"
        session.herdr_workspace_id = "w1"
        session.herdr_machine_id = session.owner_machine_id
        self.opened.append(session.id)
        return {"pane_id": "w1:p1", "workspace_id": "w1"}

    async def close_session_pane(self, session):
        return None


@pytest.fixture
def db_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'deferred.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine)
    yield factory
    engine.dispose()


def seed(factory, *, archived=False):
    db = factory()
    db.add(
        Project(
            id="proj-1",
            name="Project",
            repo_url="file:///tmp/proj",
            default_branch="main",
            working_dir="/tmp/proj",
        )
    )
    db.add(Machine(id="laptop", name="Laptop", online_status=True))
    db.add(Machine(id="desktop", name="Desktop", online_status=False))
    session = LogicalSession(
        id="sess-1",
        project_id="proj-1",
        owner_machine_id="laptop",
        status=SessionStatus.RUNNING if not archived else SessionStatus.COMPLETED,
        lease_epoch=0,
        runtime_type="opencode",
        runtime_session_id=None if archived else "ses_fake",
        working_dir="/tmp/proj",
        provider_id="prov-1",
        model_id="model-1",
        herdr_pane_id=None if archived else "w1:p1",
        herdr_machine_id=None if archived else "laptop",
        archived_at=datetime.now(timezone.utc) if archived else None,
    )
    db.add(session)
    snapshot = SessionSnapshot(
        id="snap-1",
        logical_session_id="sess-1",
        created_by="test",
        fidelity="full",
        format_version=1,
        artifact_path="/tmp/snapshot.json.gz",
        message_count=1,
        working_dir="/tmp/proj",
        git_commit="abc123",
        provider_id="prov-1",
        model_id="model-1",
    )
    db.add(snapshot)
    db.commit()
    db.close()
    return factory


def make_archive_service(db):
    adapter = FakeAdapter()
    service = SnapshotService(db, herdr=FakeHerdr())
    service.runtime._adapters["laptop"] = adapter
    return service


@pytest.mark.asyncio
async def test_lookup_session_by_runtime_and_pane(db_factory):
    factory = seed(db_factory)
    db = factory()

    by_runtime = await routes.get_session_by_runtime("ses_fake", db)
    assert by_runtime.id == "sess-1"

    by_pane = await routes.get_session_by_pane("w1:p1", machine_id=None, db=db)
    assert by_pane.id == "sess-1"

    # Pane ids are only unique per Herdr machine: w1:p1 exists on both.
    db.add(
        LogicalSession(
            id="sess-desktop",
            project_id="proj-1",
            owner_machine_id="desktop",
            status=SessionStatus.RUNNING,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id="ses_desktop",
            working_dir="/tmp/proj",
            provider_id="prov-1",
            model_id="model-1",
            herdr_pane_id="w1:p1",
            herdr_machine_id="desktop",
        )
    )
    db.commit()

    laptop = await routes.get_session_by_pane(
        "w1:p1", machine_id="laptop", db=db
    )
    desktop = await routes.get_session_by_pane(
        "w1:p1", machine_id="desktop", db=db
    )
    assert laptop.id == "sess-1"
    assert desktop.id == "sess-desktop"

    with pytest.raises(HTTPException) as runtime_error:
        await routes.get_session_by_runtime("ses_missing", db)
    assert runtime_error.value.status_code == 404

    with pytest.raises(HTTPException) as pane_error:
        await routes.get_session_by_pane("w9:p9", machine_id=None, db=db)
    assert pane_error.value.status_code == 404

    db.close()


@pytest.mark.asyncio
async def test_archive_creates_deferred_intent(db_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "snapshots_dir", str(tmp_path))
    factory = seed(db_factory)
    db = factory()
    session = db.query(LogicalSession).filter_by(id="sess-1").one()

    snapshot, intent = await make_archive_service(db).archive(
        session,
        "telegram",
        deferred_target_machine_id="desktop",
        target_dir="/tmp/proj",
        auto_restore=True,
    )

    assert snapshot.message_count == 1
    assert intent is not None
    assert intent.target_machine_id == "desktop"
    assert intent.state == "pending"
    assert intent.auto_restore is True
    assert session.archived_at is not None
    assert session.runtime_session_id is None
    assert session.herdr_pane_id is None

    event_types = [event.event_type for event in db.query(Event).all()]
    assert "session.archived" in event_types
    assert "session.deferred_restore_created" in event_types
    db.close()


@pytest.mark.asyncio
async def test_archive_unknown_target_is_rejected(db_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "snapshots_dir", str(tmp_path))
    factory = seed(db_factory)
    db = factory()
    session = db.query(LogicalSession).filter_by(id="sess-1").one()

    with pytest.raises(SnapshotError, match="not found"):
        await make_archive_service(db).archive(
            session,
            "telegram",
            deferred_target_machine_id="nope",
        )
    assert db.query(DeferredRestore).count() == 0
    db.close()


def add_intent(factory, *, state="pending", auto_restore=True, next_at=None):
    db = factory()
    intent = DeferredRestore(
        id="intent-1",
        logical_session_id="sess-1",
        snapshot_id="snap-1",
        target_machine_id="desktop",
        target_dir="/tmp/proj",
        state=state,
        auto_restore=auto_restore,
        requested_by="test",
        attempts=0,
        next_attempt_at=next_at or datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    db.add(intent)
    db.commit()
    db.close()


def patch_job(
    monkeypatch, factory, *, reachable=True, restore_ok=True, helper_missing=False
):
    class FakeHerdrService:
        def __init__(self, db):
            self.db = db

        def get_client(self, machine_id):
            if helper_missing:
                raise job.HerdrNotConfiguredError("no helper configured")
            if not reachable:
                raise ConnectionError("connection refused")
            return SimpleNamespace(panes=AsyncMock(return_value={"panes": []}))

    class FakeSnapshotService:
        def __init__(self, db):
            self.db = db

        async def restore(self, session, target, actor, **kwargs):
            if not restore_ok:
                raise SnapshotError("Working tree is dirty")
            session.archived_at = None
            session.owner_machine_id = target
            session.runtime_session_id = "ses_imported"
            session.generation = 2
            self.db.commit()
            return session

    monkeypatch.setattr(job, "SessionLocal", factory)
    monkeypatch.setattr(job, "HerdrService", FakeHerdrService)
    monkeypatch.setattr(job, "SnapshotService", FakeSnapshotService)


def as_aware(value):
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def intent_state(factory):
    db = factory()
    intent = db.query(DeferredRestore).filter_by(id="intent-1").one()
    db.refresh(intent)
    result = SimpleNamespace(
        state=intent.state,
        attempts=intent.attempts,
        next_attempt_at=as_aware(intent.next_attempt_at),
        last_error=intent.last_error,
        completed_at=intent.completed_at,
    )
    db.close()
    return result


def test_job_restores_when_target_is_available(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    patch_job(monkeypatch, factory, reachable=True, restore_ok=True)

    job.run_deferred_restore_job()

    intent = intent_state(factory)
    assert intent.state == "completed"
    assert intent.completed_at is not None

    db = factory()
    types = [event.event_type for event in db.query(Event).all()]
    assert "session.deferred_restore_completed" in types
    db.close()


def test_job_keeps_pending_while_target_is_offline(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    patch_job(monkeypatch, factory, reachable=False)

    job.run_deferred_restore_job()

    intent = intent_state(factory)
    assert intent.state == "pending"
    assert intent.attempts == 1
    assert intent.last_error and "недоступна" in intent.last_error
    assert intent.next_attempt_at > datetime.now(timezone.utc)


def test_job_marks_failed_when_helper_is_not_configured(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    patch_job(monkeypatch, factory, helper_missing=True)

    job.run_deferred_restore_job()

    intent = intent_state(factory)
    assert intent.state == "failed"
    assert intent.last_error and "не настроен" in intent.last_error


def test_job_marks_failed_when_target_validation_fails(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    patch_job(monkeypatch, factory, reachable=True, restore_ok=False)

    job.run_deferred_restore_job()

    intent = intent_state(factory)
    assert intent.state == "failed"
    assert intent.last_error and "dirty" in intent.last_error

    db = factory()
    types = [event.event_type for event in db.query(Event).all()]
    assert "session.deferred_restore_failed" in types
    db.close()


def test_job_ignores_manual_only_intents(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory, auto_restore=False)
    patch_job(monkeypatch, factory, reachable=True, restore_ok=True)

    job.run_deferred_restore_job()

    assert intent_state(factory).state == "pending"


def test_job_cancels_expired_intent(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    db = factory()
    intent = db.query(DeferredRestore).filter_by(id="intent-1").one()
    intent.created_at = datetime.now(timezone.utc) - timedelta(
        days=settings.deferred_restore_ttl_days + 1
    )
    db.commit()
    db.close()
    patch_job(monkeypatch, factory, reachable=True, restore_ok=True)

    job.run_deferred_restore_job()

    intent = intent_state(factory)
    assert intent.state == "cancelled"
    assert intent.last_error and "срок" in intent.last_error


@pytest.mark.asyncio
async def test_cancel_and_retry_deferred_restore(db_factory, monkeypatch):
    factory = seed(db_factory, archived=True)
    add_intent(factory)
    db = factory()

    cancelled = await routes.cancel_deferred_restore("sess-1", db)
    assert cancelled["state"] == "cancelled"

    db = factory()
    with pytest.raises(Exception):
        await routes.cancel_deferred_restore("sess-1", db)

    db.close()

    add_intent_ptr = factory()
    intent = add_intent_ptr.query(DeferredRestore).filter_by(id="intent-1").one()
    intent.state = "failed"
    intent.last_error = "dirty"
    intent.next_attempt_at = datetime.now(timezone.utc) - timedelta(hours=1)
    add_intent_ptr.commit()
    add_intent_ptr.close()

    db = factory()
    retried = await routes.retry_deferred_restore("sess-1", db)
    assert retried["state"] == "pending"
    assert retried["last_error"] is None
    db.close()
