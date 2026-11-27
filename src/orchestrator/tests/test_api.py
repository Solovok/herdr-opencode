import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.main import app
from app.db.session import Base, get_db
from app.models.core import SessionStatus
import uuid


# Test database
SQLALCHEMY_DATABASE_URL = "sqlite:///./test.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db():
    """Create test database."""
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db):
    """Create test client."""
    def override_get_db():
        try:
            db = TestingSessionLocal()
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client


def test_health_check(client):
    """Test health check endpoint."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["ok", "degraded"]
    assert "timestamp" in data


def test_create_project(client):
    """Test project creation."""
    project_id = f"test-project-{uuid.uuid4().hex[:8]}"
    response = client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Test Project",
        "repo_url": "https://github.com/test/repo",
        "default_branch": "main"
    })
    assert response.status_code == 201
    data = response.json()
    assert data["id"] == project_id
    assert data["name"] == "Test Project"


def test_create_machine(client):
    """Test machine registration."""
    machine_id = f"test-machine-{uuid.uuid4().hex[:8]}"
    response = client.post("/api/v1/machines", json={
        "id": machine_id,
        "name": "Test Machine",
        "platform": "linux",
        "capabilities": {"runtime": "opencode"}
    })
    assert response.status_code == 201
    data = response.json()
    assert data["id"] == machine_id
    assert data["online_status"] is True


def test_session_lifecycle(client):
    """Test complete session lifecycle."""
    # Create project
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Test Project",
        "repo_url": "https://github.com/test/repo"
    })

    # Create machine
    machine_id = f"machine-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/machines", json={
        "id": machine_id,
        "name": "Test Machine",
        "platform": "linux"
    })

    # Create session
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    response = client.post("/api/v1/sessions", json={
        "id": session_id,
        "project_id": project_id,
        "owner_machine_id": machine_id,
        "runtime_type": "opencode"
    })
    assert response.status_code == 201
    data = response.json()
    assert data["id"] == session_id
    assert data["status"] == "created"
    assert data["lease_epoch"] == 0

    # Get session
    response = client.get(f"/api/v1/sessions/{session_id}")
    assert response.status_code == 200

    # Pause session
    response = client.post(f"/api/v1/sessions/{session_id}/pause", json={
        "request_id": f"pause-{uuid.uuid4().hex}"
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "paused"

    # Resume session
    response = client.post(f"/api/v1/sessions/{session_id}/resume", json={
        "request_id": f"resume-{uuid.uuid4().hex}"
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"

    # Get events
    response = client.get(f"/api/v1/sessions/{session_id}/events")
    assert response.status_code == 200
    events = response.json()["events"]
    assert len(events) > 0
    assert events[0]["event_type"] == "session.created"


def test_idempotent_pause(client):
    """Test pause idempotency."""
    # Setup
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Test Project",
        "repo_url": "https://github.com/test/repo"
    })

    machine_id = f"machine-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/machines", json={
        "id": machine_id,
        "name": "Test Machine",
        "platform": "linux"
    })

    session_id = f"session-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/sessions", json={
        "id": session_id,
        "project_id": project_id,
        "owner_machine_id": machine_id
    })

    # Pause with same request_id twice
    request_id = f"pause-{uuid.uuid4().hex}"

    response1 = client.post(f"/api/v1/sessions/{session_id}/pause", json={
        "request_id": request_id
    })
    assert response1.status_code == 200

    response2 = client.post(f"/api/v1/sessions/{session_id}/pause", json={
        "request_id": request_id
    })
    assert response2.status_code == 200

    # Check only one pause event
    events_response = client.get(f"/api/v1/sessions/{session_id}/events")
    events = events_response.json()["events"]
    pause_events = [e for e in events if e["event_type"] == "session.status_changed"
                   and e["payload"].get("new_status") == "paused"]
    assert len(pause_events) == 1


def test_lease_transfer(client):
    """Test lease transfer between machines."""
    # Setup
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Test Project",
        "repo_url": "https://github.com/test/repo"
    })

    machine1_id = f"machine1-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/machines", json={
        "id": machine1_id,
        "name": "Machine 1",
        "platform": "linux"
    })

    machine2_id = f"machine2-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/machines", json={
        "id": machine2_id,
        "name": "Machine 2",
        "platform": "linux"
    })

    session_id = f"session-{uuid.uuid4().hex[:8]}"
    response = client.post("/api/v1/sessions", json={
        "id": session_id,
        "project_id": project_id,
        "owner_machine_id": machine1_id
    })
    initial_epoch = response.json()["lease_epoch"]

    # Transfer to machine2
    response = client.post(f"/api/v1/sessions/{session_id}/transfer", json={
        "request_id": f"transfer-{uuid.uuid4().hex}",
        "target_machine_id": machine2_id
    })
    assert response.status_code == 200
    data = response.json()
    assert data["owner_machine_id"] == machine2_id
    assert data["lease_epoch"] == initial_epoch + 1

    # Verify heartbeat from machine1 rejected
    response = client.post(
        f"/api/v1/sessions/{session_id}/heartbeat",
        params={"machine_id": machine1_id, "lease_epoch": initial_epoch}
    )
    assert response.status_code == 409  # Lease rejected


def test_event_pagination(client):
    """Test event cursor-based pagination."""
    # Setup
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Test Project",
        "repo_url": "https://github.com/test/repo"
    })

    machine_id = f"machine-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/machines", json={
        "id": machine_id,
        "name": "Test Machine",
        "platform": "linux"
    })

    session_id = f"session-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/sessions", json={
        "id": session_id,
        "project_id": project_id,
        "owner_machine_id": machine_id
    })

    # Generate multiple events
    for i in range(3):
        client.post(f"/api/v1/sessions/{session_id}/pause", json={
            "request_id": f"pause-{i}-{uuid.uuid4().hex}"
        })
        client.post(f"/api/v1/sessions/{session_id}/resume", json={
            "request_id": f"resume-{i}-{uuid.uuid4().hex}"
        })

    # Get first page
    response = client.get(f"/api/v1/sessions/{session_id}/events", params={"limit": 2})
    data = response.json()
    assert len(data["events"]) == 2
    cursor = data["cursor"]

    # Get next page
    response = client.get(f"/api/v1/sessions/{session_id}/events",
                         params={"cursor": cursor, "limit": 2})
    data = response.json()
    assert len(data["events"]) >= 1

    # Verify sequences are increasing
    assert data["events"][0]["sequence"] > cursor


def test_snapshot_returns_active_sessions(client):
    project_id = f"snap-project-{uuid.uuid4().hex[:8]}"
    machine_id = f"snap-machine-{uuid.uuid4().hex[:8]}"
    session_id = f"snap-session-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id, "name": "Snap", "repo_url": "https://example.com/r.git"
    })
    client.post("/api/v1/machines", json={
        "id": machine_id, "name": "Snap machine", "platform": "linux"
    })
    client.post("/api/v1/sessions", json={
        "id": session_id, "project_id": project_id, "owner_machine_id": machine_id
    })
    client.patch(f"/api/v1/sessions/{session_id}", json={"status": "running"})

    response = client.get("/api/v1/snapshot")
    assert response.status_code == 200
    data = response.json()
    assert any(session["id"] == session_id for session in data["sessions"])
    assert isinstance(data["permissions"], list)


def test_update_project_working_dir(client):
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Folder Project",
        "repo_url": "https://example.test/repo",
        "working_dir": "/old/path",
    })
    response = client.patch(f"/api/v1/projects/{project_id}", json={
        "working_dir": "/new/path"
    })
    assert response.status_code == 200
    assert response.json()["working_dir"] == "/new/path"


def test_archive_session_hides_it_and_can_be_unarchived(client):
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    machine_id = f"machine-{uuid.uuid4().hex[:8]}"
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    client.post("/api/v1/projects", json={
        "id": project_id,
        "name": "Archive Project",
        "repo_url": "file:///tmp/archive",
        "working_dir": "/tmp/archive",
    })
    client.post("/api/v1/machines", json={
        "id": machine_id,
        "name": "Archive Machine",
        "platform": "linux",
    })
    response = client.post("/api/v1/sessions", json={
        "id": session_id,
        "project_id": project_id,
        "owner_machine_id": machine_id,
        "runtime_type": "opencode",
        "working_dir": "/tmp/archive",
        "start_runtime": False,
    })
    assert response.status_code == 201

    response = client.post(f"/api/v1/sessions/{session_id}/archive")
    assert response.status_code == 200
    assert response.json()["archived_at"] is not None

    assert all(
        item["id"] != session_id for item in client.get("/api/v1/sessions").json()
    )
    assert any(
        item["id"] == session_id
        for item in client.get("/api/v1/sessions?include_archived=true").json()
    )

    response = client.post(f"/api/v1/sessions/{session_id}/unarchive")
    assert response.status_code == 200
    assert response.json()["archived_at"] is None
