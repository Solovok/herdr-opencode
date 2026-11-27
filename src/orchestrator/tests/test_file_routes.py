"""API tests for inbound/outbound session files."""

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.session import Base, get_db
from app.main import app
from app.models.core import Event, LogicalSession, Machine, Project

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_files.db"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db):
    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def session(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "files_dir", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "files_local_machine_id", "desktop")
    work = tmp_path / "project"
    work.mkdir()

    db_obj = TestingSessionLocal()
    suffix = uuid.uuid4().hex[:8]
    db_obj.add(Machine(id="desktop", name="Desktop"))
    db_obj.add(
        Project(id=f"proj-{suffix}", name="Project", repo_url="https://example.com/r")
    )
    logical = LogicalSession(
        id=f"sess-{suffix}",
        project_id=f"proj-{suffix}",
        status="running",
        owner_machine_id="desktop",
        runtime_session_id=f"ses_{suffix}",
        working_dir=str(work),
    )
    db_obj.add(logical)
    result = {
        "session_id": logical.id,
        "runtime_session_id": logical.runtime_session_id,
        "work": work,
    }
    db_obj.commit()
    db_obj.close()
    return result


def test_inbox_upload(client, session):
    sid = session["session_id"]

    response = client.post(
        f"/api/v1/sessions/{sid}/files",
        params={"name": "ТЗ.txt"},
        content=b"hello",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["size"] == 5
    assert body["name"].endswith("ТЗ.txt")
    assert os.path.isfile(body["path"])


def test_outbound_request_emits_event_and_serves_file(client, session):
    sid = session["session_id"]
    rid = session["runtime_session_id"]
    path = session["work"] / "report.pdf"
    path.write_bytes(b"%PDF-1.4")

    response = client.post(
        f"/api/v1/runtime/{rid}/files",
        json={"path": "report.pdf", "caption": "готово"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "report.pdf"

    db_obj = TestingSessionLocal()
    event = (
        db_obj.query(Event)
        .filter(Event.logical_session_id == sid)
        .order_by(Event.sequence.desc())
        .first()
    )
    assert event.event_type == "session.file_ready"
    assert event.payload["token"] == body["token"]
    assert event.payload["caption"] == "готово"
    db_obj.close()

    download = client.get(f"/api/v1/files/{body['token']}")
    assert download.status_code == 200
    assert download.content == b"%PDF-1.4"


def test_outbound_rejects_file_outside_project(client, session, tmp_path):
    rid = session["runtime_session_id"]
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")

    response = client.post(
        f"/api/v1/runtime/{rid}/files",
        json={"path": str(outside)},
    )

    assert response.status_code == 400
    assert "вне рабочей папки" in response.json()["detail"]


def test_unknown_file_token_returns_404(client, session):
    response = client.get("/api/v1/files/" + "a" * 32)
    assert response.status_code == 404


@pytest.fixture
def remote_session(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "files_dir", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "files_local_machine_id", "desktop")
    work = tmp_path / "remote-project"
    work.mkdir()

    db_obj = TestingSessionLocal()
    suffix = uuid.uuid4().hex[:8]
    db_obj.add(Machine(id="worker", name="Laptop"))
    db_obj.add(
        Project(id=f"rproj-{suffix}", name="Remote", repo_url="https://example.com/r")
    )
    logical = LogicalSession(
        id=f"rsess-{suffix}",
        project_id=f"rproj-{suffix}",
        status="running",
        owner_machine_id="worker",
        runtime_session_id=f"rses_{suffix}",
        working_dir=str(work),
    )
    db_obj.add(logical)
    result = {
        "session_id": logical.id,
        "runtime_session_id": logical.runtime_session_id,
        "work": work,
    }
    db_obj.commit()
    db_obj.close()
    return result


def test_runtime_info_reports_working_dir(client, session):
    response = client.get(
        f"/api/v1/runtime/{session['runtime_session_id']}/info"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["working_dir"] == str(session["work"])
    assert body["local"] is True


def test_outbound_upload_stages_bytes_and_emits_event(client, session):
    response = client.post(
        f"/api/v1/runtime/{session['runtime_session_id']}/files/upload",
        params={"name": "report.pdf", "caption": "готово"},
        content=b"%PDF-1.4",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "report.pdf"
    assert body["size"] == 8

    download = client.get(f"/api/v1/files/{body['token']}")
    assert download.status_code == 200
    assert download.content == b"%PDF-1.4"

    db_obj = TestingSessionLocal()
    event = (
        db_obj.query(Event)
        .filter(Event.logical_session_id == session["session_id"])
        .order_by(Event.sequence.desc())
        .first()
    )
    assert event.event_type == "session.file_ready"
    db_obj.close()


def test_outbound_upload_rejects_unknown_extension(client, session):
    response = client.post(
        f"/api/v1/runtime/{session['runtime_session_id']}/files/upload",
        params={"name": "run.sh"},
        content=b"echo hi",
    )
    assert response.status_code == 400
    assert "не разрешён" in response.json()["detail"]


def test_remote_inbox_is_pushed_through_the_helper(
    client, remote_session, monkeypatch
):
    import app.api.routes as routes

    calls = []

    class FakeClient:
        async def write_inbox(self, session_id, name, data):
            calls.append((session_id, name, data))
            return {
                "path": f"/home/user/.local/share/herdr-machine/inbox/{session_id}/x-{name}",
                "name": f"x-{name}",
                "size": len(data),
            }

    class FakeHerdrService:
        def __init__(self, db):
            self.db = db

        def get_client(self, machine_id):
            calls.append(("machine", machine_id))
            return FakeClient()

    monkeypatch.setattr(routes, "HerdrService", FakeHerdrService)

    response = client.post(
        f"/api/v1/sessions/{remote_session['session_id']}/files",
        params={"name": "tz.pdf"},
        content=b"%PDF",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["path"].startswith("/home/user/.local/share/herdr-machine/inbox/")
    assert calls[0] == ("machine", "worker")
    assert calls[1][0] == remote_session["session_id"]
    assert calls[1][1] == "tz.pdf"
    assert calls[1][2] == b"%PDF"
