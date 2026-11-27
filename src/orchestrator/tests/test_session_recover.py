"""Tests for restoring OpenCode inside already-restored Herdr panes."""

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# tests run from src/orchestrator; herdr_service imports the shared src tree.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.db.session import Base
from app.jobs import session_recover
from app.jobs.session_recover import _recover_machine
from app.models.core import Event, LogicalSession, Machine, Project, SessionStatus


class FakeHerdr:
    def __init__(self, panes, status="started"):
        self._panes = panes
        self.status = status
        self.started = []

    async def panes(self, machine_id):
        return {"panes": self._panes}

    async def start_agent(
        self, machine_id, pane_id, runtime_session_id, cwd, name=None
    ):
        self.started.append((machine_id, pane_id, runtime_session_id, cwd))
        return {"status": self.status, "pane_id": pane_id}


@pytest.fixture
def db():
    session_recover._retry_after.clear()
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    session.add(
        Project(
            id="proj",
            name="Project",
            repo_url="file:///tmp/proj",
            default_branch="main",
            working_dir="/tmp/proj",
        )
    )
    session.add(
        Machine(
            id="desktop",
            name="Desktop",
            online_status=True,
            helper_api_url="http://desktop:49375",
            helper_credential_key="helper",
            runtime_api_url="http://desktop:49374",
            runtime_credential_key="runtime",
        )
    )
    session.add(
        LogicalSession(
            id="sess-1",
            project_id="proj",
            owner_machine_id="desktop",
            status=SessionStatus.RUNNING,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id="ses_1",
            working_dir="/tmp/proj",
            herdr_pane_id="w1:p1",
            herdr_workspace_id="w1",
            herdr_machine_id="desktop",
        )
    )
    session.commit()
    yield session
    session.close()


def pane(agent=None, session_id=None, pane_id="w1:p1"):
    return {
        "pane_id": pane_id,
        "workspace_id": "w1",
        "agent": agent,
        "agent_status": "idle" if agent else None,
        "agent_session_id": session_id,
        "cwd": "/tmp/proj",
        "title": "OC | Project" if agent else "shell",
    }


@pytest.mark.asyncio
async def test_recovers_shell_pane_with_correct_session(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    herdr = FakeHerdr([pane()])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 1
    assert herdr.started == [("desktop", "w1:p1", "ses_1", "/tmp/proj")]
    event = db.query(Event).filter_by(event_type="session.pane_recovered").one()
    assert event.payload["session_id"] == "sess-1"


@pytest.mark.asyncio
async def test_skips_pane_already_running_correct_session(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    herdr = FakeHerdr([pane(agent="opencode", session_id="ses_1")])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 0
    assert herdr.started == []


@pytest.mark.asyncio
async def test_skips_busy_pane_with_another_session(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    herdr = FakeHerdr([pane(agent="opencode", session_id="ses_other")])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 0
    assert herdr.started == []


@pytest.mark.asyncio
async def test_skips_missing_pane(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    missing = pane(pane_id="w9:p9")
    missing["workspace_id"] = "w9"
    herdr = FakeHerdr([missing])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 0
    assert herdr.started == []


@pytest.mark.asyncio
async def test_skips_pane_that_is_still_starting_opencode(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    starting = pane()
    starting["title"] = "OC | Starting"
    herdr = FakeHerdr([starting])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 0
    assert herdr.started == []


@pytest.mark.asyncio
async def test_falls_back_to_workspace_root_pane(db):
    machine = db.query(Machine).filter_by(id="desktop").one()
    herdr = FakeHerdr([pane(pane_id="w1:p2")])

    recovered = await _recover_machine(db, machine, herdr)

    assert recovered == 1
    assert herdr.started[0][1] == "w1:p2"
    session = db.query(LogicalSession).filter_by(id="sess-1").one()
    assert session.herdr_pane_id == "w1:p2"
