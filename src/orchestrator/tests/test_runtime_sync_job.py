"""Tests for the runtime sync job isolation."""

import asyncio
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.jobs import runtime_sync
from app.models.core import LogicalSession, Machine, Project, SessionStatus


@pytest.fixture(autouse=True)
def clear_cooldowns():
    runtime_sync._cooldown_until.clear()
    yield
    runtime_sync._cooldown_until.clear()


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    db = Session()
    db.add(Project(id="p", name="P", repo_url="file:///tmp/p"))
    db.add(Machine(id="m", name="M", online_status=True))
    db.add(Machine(id="m2", name="M2", online_status=True))
    for session_id, machine_id in (("s1", "m"), ("s2", "m2")):
        db.add(
            LogicalSession(
                id=session_id,
                project_id="p",
                owner_machine_id=machine_id,
                status=SessionStatus.RUNNING,
                lease_epoch=0,
                runtime_session_id=f"ses_{session_id}",
            )
        )
    db.commit()
    db.close()
    return Session


@pytest.mark.asyncio
async def test_sync_all_runs_sessions_concurrently(monkeypatch, session_factory):
    """A slow machine must not delay sessions that are already responding."""
    monkeypatch.setattr(runtime_sync, "SessionLocal", session_factory)

    started = []
    finished = []

    class FakeService:
        def __init__(self, db, adapter_timeout=30.0):
            self.db = db
            self.last_sync_unreachable = False
            self._adapters = {}

        async def sync_session(self, session):
            started.append(session.id)
            await asyncio.sleep(0.2 if session.id == "s2" else 0.01)
            finished.append(session.id)

    monkeypatch.setattr(runtime_sync, "RuntimeService", FakeService)

    started_at = time.monotonic()
    await runtime_sync._sync_all()
    elapsed = time.monotonic() - started_at

    assert set(started) == {"s1", "s2"}
    assert finished[0] == "s1"
    assert elapsed < 0.35


@pytest.mark.asyncio
async def test_sync_all_continues_after_one_session_fails(
    monkeypatch, session_factory
):
    monkeypatch.setattr(runtime_sync, "SessionLocal", session_factory)

    synced = []

    class FakeService:
        def __init__(self, db, adapter_timeout=30.0):
            self.db = db
            self.last_sync_unreachable = False
            self._adapters = {}

        async def sync_session(self, session):
            if session.id == "s1":
                raise RuntimeError("runtime is down")
            synced.append(session.id)

    monkeypatch.setattr(runtime_sync, "RuntimeService", FakeService)

    await runtime_sync._sync_all()

    assert synced == ["s2"]


@pytest.mark.asyncio
async def test_unreachable_machine_is_skipped_after_failure(
    monkeypatch, session_factory
):
    monkeypatch.setattr(runtime_sync, "SessionLocal", session_factory)

    attempts = []

    class FakeService:
        def __init__(self, db, adapter_timeout=30.0):
            self.db = db
            self.last_sync_unreachable = False
            self._adapters = {}

        async def sync_session(self, session):
            attempts.append(session.id)
            if session.id == "s1":
                self.last_sync_unreachable = True

    monkeypatch.setattr(runtime_sync, "RuntimeService", FakeService)

    await runtime_sync._sync_all()
    assert set(attempts) == {"s1", "s2"}

    attempts.clear()
    await runtime_sync._sync_all()
    assert attempts == ["s2"]
