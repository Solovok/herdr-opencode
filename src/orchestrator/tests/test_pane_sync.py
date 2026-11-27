"""Tests for following OpenCode session switches inside Herdr panes."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.core import Event, LogicalSession, Machine, Project, SessionStatus
from app.services import pane_sync
from app.services.pane_sync import PaneSyncService, match_runtime_session


class FakeHerdr:
    def __init__(self, panes):
        self._panes = panes

    async def panes(self, machine_id):
        return {"panes": self._panes}


class FakeAdapter:
    def __init__(self, sessions, detail=None):
        self.sessions = sessions
        self.detail = detail or {}

    async def list_sessions(self, limit=100):
        return self.sessions

    async def get_session(self, session_id):
        return self.detail or {
            "id": session_id,
            "title": "Imported",
            "location": {"directory": "/tmp/proj"},
            "model": {"providerID": "prov", "id": "model"},
        }

    async def close(self):
        return None


class FakeRuntime:
    def __init__(self, adapter):
        self.adapter = adapter
        self._adapters = {"laptop": adapter}

    def get_adapter(self, machine_id):
        return self.adapter


@pytest.fixture
def db():
    pane_sync._pending.clear()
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
            id="laptop",
            name="Laptop",
            online_status=True,
            helper_api_url="http://laptop:49375",
            helper_credential_key="helper",
            runtime_api_url="http://laptop:49374",
            runtime_credential_key="runtime",
        )
    )
    session.add(
        LogicalSession(
            id="sess-old",
            project_id="proj",
            owner_machine_id="laptop",
            status=SessionStatus.RUNNING,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id="ses_old",
            working_dir="/tmp/proj",
            herdr_pane_id="w1:p1",
            herdr_workspace_id="w1",
            herdr_machine_id="laptop",
        )
    )
    session.add(
        LogicalSession(
            id="sess-new",
            project_id="proj",
            owner_machine_id="laptop",
            status=SessionStatus.READY,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id="ses_new",
            working_dir="/tmp/proj",
        )
    )
    session.commit()
    yield session
    session.close()


def pane(title="OC | New title", pane_id="w1:p1"):
    return {
        "pane_id": pane_id,
        "workspace_id": "w1",
        "workspace_label": "ws",
        "title": title,
        "cwd": "/tmp/proj",
        "agent": "opencode",
        "agent_status": "idle",
    }


SESSIONS = [
    {
        "id": "ses_old",
        "title": "Old title",
        "location": {"directory": "/tmp/proj"},
        "time": {"updated": 10},
    },
    {
        "id": "ses_new",
        "title": "New title",
        "location": {"directory": "/tmp/proj"},
        "time": {"updated": 20},
    },
]


class TestMatchRuntimeSession:
    def test_exact_title(self):
        match = match_runtime_session(pane("OC | New title"), SESSIONS)
        assert match["id"] == "ses_new"

    def test_truncated_title(self):
        match = match_runtime_session(
            pane("OC | New tit…"), SESSIONS
        )
        assert match["id"] == "ses_new"

    def test_other_directory_is_ignored(self):
        sessions = [
            {
                "id": "ses_other",
                "title": "New title",
                "location": {"directory": "/tmp/other"},
            }
        ]
        assert match_runtime_session(pane("OC | New title"), sessions) is None

    def test_ambiguous_title_keeps_current(self):
        sessions = [
            {"id": "ses_a", "title": "Same", "location": {"directory": "/tmp/proj"}},
            {"id": "ses_b", "title": "Same", "location": {"directory": "/tmp/proj"}},
        ]
        assert match_runtime_session(pane("OC | Same"), sessions) is None
        match = match_runtime_session(
            pane("OC | Same"), sessions, current_runtime_id="ses_b"
        )
        assert match["id"] == "ses_b"

    def test_child_session_is_ignored(self):
        sessions = [
            {
                "id": "ses_child",
                "title": "New title",
                "parentID": "ses_parent",
                "location": {"directory": "/tmp/proj"},
            }
        ]
        assert match_runtime_session(pane("OC | New title"), sessions) is None


@pytest.mark.asyncio
async def test_pane_switch_moves_binding_and_emits_event(db):
    service = PaneSyncService(
        db,
        herdr=FakeHerdr([pane()]),
        runtime=FakeRuntime(FakeAdapter(SESSIONS)),
    )

    assert await service.sync() == []
    changed = await service.sync()

    assert len(changed) == 1
    assert changed[0]["old_session_id"] == "sess-old"
    assert changed[0]["new_session_id"] == "sess-new"

    old = db.query(LogicalSession).filter_by(id="sess-old").one()
    new = db.query(LogicalSession).filter_by(id="sess-new").one()
    assert old.herdr_pane_id is None
    assert new.herdr_pane_id == "w1:p1"
    assert new.herdr_workspace_id == "w1"

    events = db.query(Event).filter(Event.event_type == "session.pane_switched").all()
    assert len(events) == 1
    assert events[0].payload["runtime_session_id"] == "ses_new"


@pytest.mark.asyncio
async def test_unknown_pane_session_is_imported(db):
    sessions = [
        {
            "id": "ses_unknown",
            "title": "Important old dialog",
            "location": {"directory": "/tmp/proj"},
            "time": {"updated": 30},
        }
    ]
    adapter = FakeAdapter(
        sessions,
        detail={
            "id": "ses_unknown",
            "title": "Important old dialog",
            "location": {"directory": "/tmp/proj"},
            "model": {"providerID": "prov", "id": "model"},
        },
    )
    service = PaneSyncService(
        db,
        herdr=FakeHerdr([pane("OC | Important old dialog")]),
        runtime=FakeRuntime(adapter),
    )

    await service.sync()
    changed = await service.sync()

    assert len(changed) == 1
    new_id = changed[0]["new_session_id"]
    imported = db.query(LogicalSession).filter_by(id=new_id).one()
    assert imported.runtime_session_id == "ses_unknown"
    assert imported.herdr_pane_id == "w1:p1"
    assert imported.working_dir == "/tmp/proj"


@pytest.mark.asyncio
async def test_same_pane_id_on_another_machine_is_not_detached(db):
    """Pane ids are only unique per Herdr session; w1:p1 exists everywhere."""
    db.add(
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
    db.add(
        LogicalSession(
            id="sess-desktop",
            project_id="proj",
            owner_machine_id="desktop",
            status=SessionStatus.RUNNING,
            lease_epoch=0,
            runtime_type="opencode",
            runtime_session_id="ses_desktop",
            working_dir="/tmp/proj",
            herdr_pane_id="w1:p1",
            herdr_workspace_id="w1",
            herdr_machine_id="desktop",
        )
    )
    db.commit()

    laptop = db.query(Machine).filter_by(id="laptop").one()
    adapter = FakeAdapter(SESSIONS)
    service = PaneSyncService(
        db,
        herdr=FakeHerdr([pane()]),
        runtime=FakeRuntime(adapter),
    )

    assert await service._sync_pane(laptop, pane(), SESSIONS, adapter) is None
    changed = await service._sync_pane(laptop, pane(), SESSIONS, adapter)
    assert changed is not None

    desktop = db.query(LogicalSession).filter_by(id="sess-desktop").one()
    assert desktop.herdr_pane_id == "w1:p1"
    assert desktop.herdr_machine_id == "desktop"

    imported = db.query(LogicalSession).filter_by(
        runtime_session_id="ses_new", owner_machine_id="laptop"
    ).one()
    assert imported.herdr_pane_id == "w1:p1"
    assert imported.herdr_machine_id == "laptop"


@pytest.mark.asyncio
async def test_closed_pane_detaches_session_and_emits_event(db):
    session = LogicalSession(
        id="sess-stale",
        project_id="proj",
        owner_machine_id="laptop",
        status=SessionStatus.RUNNING,
        lease_epoch=0,
        runtime_type="opencode",
        runtime_session_id="ses_stale",
        working_dir="/tmp/proj",
        herdr_pane_id="w9:p1",
        herdr_workspace_id="w9",
        herdr_machine_id="laptop",
    )
    db.add(session)
    db.commit()

    service = PaneSyncService(
        db,
        herdr=FakeHerdr([pane()]),
        runtime=FakeRuntime(FakeAdapter(SESSIONS)),
    )
    await service.sync()

    stale = db.query(LogicalSession).filter_by(id="sess-stale").one()
    assert stale.herdr_pane_id is None
    assert stale.herdr_workspace_id is None
    assert stale.herdr_machine_id is None
    event = (
        db.query(Event)
        .filter(Event.event_type == "session.pane_closed")
        .one()
    )
    assert event.payload["pane_id"] == "w9:p1"
