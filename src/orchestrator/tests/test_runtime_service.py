"""Tests for runtime control and event sequencing."""

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.core import (
    Event,
    LogicalSession,
    Machine,
    PermissionRequest,
    Project,
    SessionMessage,
    SessionStatus,
)
from app.models.usage import UsageRecord
from app.core.config import settings
from app.services.runtime_service import RuntimeService
from app.services.session_manager import SessionManager
from app.services.snapshot_service import SnapshotError, SnapshotService
from adapters.base import TimeoutError as AdapterTimeoutError
from credentials.manager import CredentialManager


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
        self.permissions = [
            {"id": "per_1", "action": "shell", "resources": ["echo hi"]}
        ]
        self.forms = []
        self.interrupted = 0
        self.sent = []
        self.permission_decisions = []

    async def start_session(self, config):
        return "ses_fake"

    async def send_message(self, session_id, text, timeout=None):
        self.sent.append((session_id, text))
        return "msg_new"

    async def get_session(self, session_id):
        return {
            "id": session_id,
            "outcome": "succeeded",
            "tokens": {
                "input": 100,
                "output": 20,
                "reasoning": 0,
                "cache": {"read": 10},
            },
            "cost": 0.05,
        }

    async def list_messages(self, session_id, limit=50, order="desc", cursor=None):
        return self.messages

    async def list_permissions(self, session_id):
        return self.permissions

    async def list_forms(self, session_id):
        return self.forms

    async def request_permission_decision(
        self, session_id, permission_id, approved, always=False
    ):
        self.permission_decisions.append((permission_id, approved, always))

    async def interrupt(self, session_id):
        self.interrupted += 1
        return True

    async def export_session(self, session_id):
        return {
            "info": {"id": session_id},
            "messages": [{"id": "msg_1", "type": "user", "text": "hello"}],
        }

    async def list_model_details(self):
        return [{"id": "model-1", "providerID": "prov-1", "enabled": True}]

    async def import_session(self, data, project_dir):
        return "ses_imported"

    async def reply_form(self, session_id, form_id, answer):
        return None


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def seeded(db):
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
    db.add(
        LogicalSession(
            id="sess-1",
            project_id="proj-1",
            owner_machine_id="laptop",
            status=SessionStatus.CREATED,
            lease_epoch=0,
            runtime_type="opencode",
            working_dir="/tmp/proj",
            provider_id="prov-1",
            model_id="model-1",
        )
    )
    db.commit()
    return db


def make_service(db, adapter):
    service = RuntimeService(db)
    service._adapters["laptop"] = adapter
    return service


class FakeHerdr:
    def __init__(self, git=None):
        self.git = git or {
            "dirty": False,
            "changed_files": [],
            "head": "abc123",
            "branch": "main",
        }
        self.opened = []
        self.closed = []
        self.synced = None

    async def git_status(self, machine_id, path):
        return dict(self.git)

    async def git_sync(self, machine_id, path, commit, remote="", fetch_url=""):
        self.synced = (machine_id, path, commit, remote, fetch_url)
        self.git = {**self.git, "head": commit, "dirty": False}
        return {"status": "aligned", "head": commit}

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
        self.closed.append(session.id)


@pytest.mark.asyncio
async def test_start_runtime_sets_session_id(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()

    result = await service.start_runtime(session, initial_prompt="do work")

    assert result.runtime_session_id == "ses_fake"
    assert result.status == SessionStatus.RUNNING
    assert adapter.sent == [("ses_fake", "do work")]
    events = seeded.query(Event).order_by(Event.sequence).all()
    assert [event.sequence for event in events] == [1, 2, 3]


@pytest.mark.asyncio
async def test_send_message_records_local_message(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    message = await service.send_message(session, "hello", actor="telegram")

    assert message.role == "user"
    assert message.text == "hello"
    assert message.runtime_message_id == "msg_new"
    assert session.status == SessionStatus.RUNNING


@pytest.mark.asyncio
async def test_sync_imports_messages_permissions_and_usage(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    result = await service.sync_session(session)

    assert result["messages_added"] == 2
    assert result["permissions_pending"] == 1
    assert session.status == SessionStatus.WAITING_PERMISSION

    messages = seeded.query(SessionMessage).all()
    assert {message.runtime_message_id for message in messages} == {
        "msg_u1",
        "msg_a1",
    }

    permission = seeded.query(PermissionRequest).first()
    assert permission.status == "pending"
    assert permission.action == "shell"

    usage = seeded.query(UsageRecord).all()
    assert len(usage) == 1
    assert usage[0].tokens_input == 100

    event_types = [event.event_type for event in seeded.query(Event).all()]
    assert "session.message_added" in event_types
    assert "session.permission_requested" in event_types

    # A second sync must not duplicate messages, permissions or usage.
    await service.sync_session(session)
    assert seeded.query(SessionMessage).count() == 2
    assert seeded.query(PermissionRequest).count() == 1
    assert seeded.query(UsageRecord).count() == 1


class StreamingAdapter(FakeAdapter):
    def __init__(self):
        super().__init__()
        self.messages = [
            {"id": "msg_u1", "type": "user", "text": "do it"},
            {
                "id": "msg_a1",
                "type": "assistant",
                "content": [
                    {"type": "tool", "name": "shell", "state": {"status": "running"}}
                ],
                "time": {},
            },
        ]


@pytest.mark.asyncio
async def test_assistant_answer_emitted_only_after_completion(seeded):
    adapter = StreamingAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    def message_events():
        return [
            event
            for event in seeded.query(Event)
            .filter(Event.event_type == "session.message_added")
            .all()
        ]

    await service.sync_session(session)

    # A streaming assistant turn with only tool markers must not reach the
    # gateway; the user message is already complete and must be sent.
    assert [e.payload["runtime_message_id"] for e in message_events()] == ["msg_u1"]

    adapter.messages[1] = {
        "id": "msg_a1",
        "type": "assistant",
        "content": [
            {"type": "tool", "name": "shell", "state": {"status": "completed"}},
            {"type": "text", "text": "final answer"},
        ],
        "time": {"completed": 1},
        "finish": "stop",
    }
    await service.sync_session(session)

    events = [
        e for e in message_events() if e.payload["runtime_message_id"] == "msg_a1"
    ]
    assert len(events) == 1
    assert "final answer" in events[0].payload["text"]

    # A later sync must not re-send the same completed message.
    await service.sync_session(session)
    events = [
        e for e in message_events() if e.payload["runtime_message_id"] == "msg_a1"
    ]
    assert len(events) == 1


@pytest.mark.asyncio
async def test_completed_tool_only_assistant_message_is_not_emitted(seeded):
    adapter = FakeAdapter()
    adapter.messages = [
        {
            "id": "msg_t1",
            "type": "assistant",
            "content": [
                {"type": "tool", "name": "shell", "state": {"status": "completed"}}
            ],
            "time": {"completed": 1},
            "finish": "tool-calls",
        },
    ]
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    await service.sync_session(session)

    assert (
        seeded.query(Event)
        .filter(Event.event_type == "session.message_added")
        .count()
        == 0
    )


@pytest.mark.asyncio
async def test_long_assistant_event_is_not_truncated(seeded):
    adapter = FakeAdapter()
    long_text = "A" * 5_000
    adapter.messages = [
        {
            "id": "msg_a_long",
            "type": "assistant",
            "content": [{"type": "text", "text": long_text}],
            "time": {"completed": 1},
        }
    ]
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    await service.sync_session(session)

    event = (
        seeded.query(Event)
        .filter(
            Event.event_type == "session.message_added",
            Event.payload["runtime_message_id"].as_string() == "msg_a_long",
        )
        .one()
    )
    assert len(event.payload["text"]) == len(long_text)


@pytest.mark.asyncio
async def test_form_resolution_is_emitted_once_when_form_disappears(seeded):
    adapter = FakeAdapter()
    adapter.forms = [
        {
            "id": "form_1",
            "title": "Choose",
            "fields": [{"key": "answer", "type": "string"}],
        }
    ]
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    await make_service(seeded, adapter).sync_session(session)
    assert (
        seeded.query(Event)
        .filter(Event.event_type == "session.form_requested")
        .count()
        == 1
    )

    adapter.forms = []
    await make_service(seeded, adapter).sync_session(session)
    resolved = (
        seeded.query(Event)
        .filter(Event.event_type == "session.form_resolved")
        .all()
    )
    assert len(resolved) == 1
    assert resolved[0].payload["form_id"] == "form_1"

    await make_service(seeded, adapter).sync_session(session)
    assert (
        seeded.query(Event)
        .filter(Event.event_type == "session.form_resolved")
        .count()
        == 1
    )


@pytest.mark.asyncio
async def test_permission_decision_is_idempotent(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()
    await service.sync_session(session)

    first = await service.decide_permission(
        session, "per_1", approved=True, actor="test", request_id="req-1"
    )
    second = await service.decide_permission(
        session, "per_1", approved=True, actor="test", request_id="req-1"
    )

    assert first.status == "approved"
    assert second.id == first.id
    assert adapter.permission_decisions == [("per_1", True, False)]
    assert session.status == SessionStatus.RUNNING

    with pytest.raises(ValueError):
        await service.decide_permission(
            session, "per_1", approved=False, actor="test", request_id="req-2"
        )


@pytest.mark.asyncio
async def test_stop_interrupts_and_cancels(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    result = await service.stop(session, actor="test", request_id="stop-1")

    assert result.status == SessionStatus.CANCELLED
    assert result.completed_at is not None
    assert adapter.interrupted == 1


def test_event_sequence_is_monotonic(db):
    project = Project(id="p", name="P", repo_url="file:///tmp/p")
    machine = Machine(id="m", name="M", online_status=True)
    session = LogicalSession(
        id="s",
        project_id="p",
        owner_machine_id="m",
        status=SessionStatus.CREATED,
        lease_epoch=0,
    )
    db.add_all([project, machine, session])
    db.commit()

    manager = SessionManager(db)
    for index in range(5):
        manager.record_event("s", "test.event", {"index": index})
    db.commit()

    sequences = [event.sequence for event in db.query(Event).order_by(Event.sequence)]
    assert sequences == [1, 2, 3, 4, 5]

    timestamps = [
        event.timestamp for event in db.query(Event).order_by(Event.sequence)
    ]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == 5


def test_failed_event_does_not_mark_request_as_completed(db):
    """A retry must not treat a failed request as a successful one."""
    project = Project(id="p", name="P", repo_url="file:///tmp/p")
    machine = Machine(id="m", name="M", online_status=True)
    session = LogicalSession(
        id="s",
        project_id="p",
        owner_machine_id="m",
        status=SessionStatus.CREATED,
        lease_epoch=0,
    )
    db.add_all([project, machine, session])
    db.commit()

    manager = SessionManager(db)
    manager.record_event(
        "s", "session.transfer_failed", {"request_id": "req-1"}
    )
    db.commit()

    assert manager.is_request_processed("s", "req-1") is True
    assert manager.has_event("s", "session.transfer_completed", "req-1") is False

    manager.record_event(
        "s", "session.transfer_completed", {"request_id": "req-1"}
    )
    db.commit()

    assert manager.has_event("s", "session.transfer_completed", "req-1") is True


@pytest.mark.asyncio
async def test_align_target_git_when_head_differs(seeded):
    service = RuntimeService(seeded)
    herdr = FakeHerdr(
        {
            "dirty": False,
            "changed_files": [],
            "head": "old",
            "branch": "main",
            "remote": "git@example:repo.git",
        }
    )
    service.herdr = herdr

    await service._align_target_git(
        "target",
        "/tmp/proj",
        {"head": "new", "remote": "git@example:repo.git"},
        "laptop",
    )

    assert herdr.synced == (
        "target",
        "/tmp/proj",
        "new",
        "git@example:repo.git",
        "",
    )


@pytest.mark.asyncio
async def test_align_target_git_skips_matching_head(seeded):
    service = RuntimeService(seeded)
    herdr = FakeHerdr(
        {"dirty": False, "changed_files": [], "head": "same", "branch": "main"}
    )
    service.herdr = herdr

    await service._align_target_git(
        "target", "/tmp/proj", {"head": "same", "remote": ""}, "laptop"
    )

    assert herdr.synced is None


@pytest.mark.asyncio
async def test_snapshot_create_and_restore(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "snapshots_dir", str(tmp_path))

    adapter = FakeAdapter()
    adapter.permissions = []
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    session.working_dir = "/tmp/proj"
    session.status = SessionStatus.RUNNING
    seeded.commit()

    herdr = FakeHerdr()
    snapshots = SnapshotService(seeded, runtime=service, herdr=herdr)
    snapshot = await snapshots.create(session, "test")

    assert snapshot.fidelity == "full"
    assert Path(snapshot.artifact_path).exists()
    assert snapshot.message_count == 1
    assert snapshot.git_commit == "abc123"

    # Archive detaches the live runtime binding.
    session.archived_at = datetime.now(timezone.utc)
    session.runtime_session_id = None
    seeded.commit()

    service._adapters["target"] = FakeAdapter()
    restored = await snapshots.restore(
        session, "target", "test", request_id="restore-1"
    )

    assert restored.owner_machine_id == "target"
    assert restored.runtime_session_id == "ses_imported"
    assert restored.generation == 2
    assert restored.archived_at is None
    assert restored.restored_from_snapshot_id == snapshot.id
    assert herdr.opened == [session.id]


@pytest.mark.asyncio
async def test_snapshot_rejects_dirty_git(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "snapshots_dir", str(tmp_path))
    adapter = FakeAdapter()
    adapter.permissions = []
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    session.working_dir = "/tmp/proj"
    seeded.commit()

    herdr = FakeHerdr(
        {"dirty": True, "changed_files": [" M app.py"], "head": "abc123", "branch": "main"}
    )
    snapshots = SnapshotService(seeded, runtime=service, herdr=herdr)

    with pytest.raises(SnapshotError, match="dirty"):
        await snapshots.create(session, "test")


@pytest.mark.asyncio
async def test_snapshot_rejects_busy_session(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "snapshots_dir", str(tmp_path))
    adapter = FakeAdapter()
    adapter.permissions = []
    adapter.get_session = AsyncMock(
        return_value={"time": {"busy": 10, "idle": 5}}
    )
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    session.working_dir = "/tmp/proj"
    seeded.commit()

    snapshots = SnapshotService(seeded, runtime=service, herdr=FakeHerdr())

    with pytest.raises(SnapshotError, match="safe point"):
        await snapshots.create(session, "test")


class UnreachableAdapter(FakeAdapter):
    def __init__(self):
        super().__init__()
        self.get_session_calls = 0

    async def get_session(self, session_id):
        self.get_session_calls += 1
        raise AdapterTimeoutError("OpenCode request timed out")


@pytest.mark.asyncio
async def test_transfer_fails_fast_when_source_runtime_unreachable(seeded):
    source = UnreachableAdapter()
    service = make_service(seeded, source)
    service._adapters["target"] = FakeAdapter()
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    with pytest.raises(ValueError, match="unreachable"):
        await service.transfer_runtime(
            session, "target", actor="test", request_id="transfer-dead-source"
        )

    # The preflight must reject the transfer before it mutates anything.
    assert (
        seeded.query(Event)
        .filter(
            Event.event_type.in_(
                ["session.transfer_started", "session.transfer_failed"]
            )
        )
        .count()
        == 0
    )


@pytest.mark.asyncio
async def test_failed_transfer_is_not_treated_as_already_processed(seeded):
    source = UnreachableAdapter()
    service = make_service(seeded, source)
    service._adapters["target"] = FakeAdapter()
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    for _ in range(2):
        with pytest.raises(ValueError, match="unreachable"):
            await service.transfer_runtime(
                session, "target", actor="test", request_id="same-request"
            )

    # A failed request must be retried, not silently returned as success.
    assert source.get_session_calls == 2


@pytest.mark.asyncio
async def test_activate_fails_fast_when_owner_runtime_unreachable(seeded):
    service = make_service(seeded, UnreachableAdapter())
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    session.archived_at = datetime.now(timezone.utc)
    seeded.commit()

    with pytest.raises(ValueError, match="unreachable"):
        await service.activate(
            session, "laptop", actor="test", request_id="activate-dead-owner"
        )

    assert session.archived_at is not None
    assert (
        seeded.query(Event)
        .filter(Event.event_type == "session.reopened")
        .count()
        == 0
    )


@pytest.mark.asyncio
async def test_transfer_blocks_dirty_source_tree(seeded):
    source = FakeAdapter()
    source.permissions = []
    service = make_service(seeded, source)
    service._adapters["target"] = FakeAdapter()
    service.herdr = FakeHerdr(
        {
            "dirty": True,
            "changed_files": [" M app.py"],
            "head": "abc123",
            "branch": "main",
        }
    )
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    session.working_dir = "/tmp/proj"
    seeded.commit()

    with pytest.raises(ValueError, match="dirty"):
        await service.transfer_runtime(
            session, "target", actor="test", request_id="xfer-dirty"
        )

    assert source.interrupted == 0


@pytest.mark.asyncio
async def test_transfer_is_idempotent(seeded):
    adapter = FakeAdapter()
    adapter.permissions = []
    target = FakeAdapter()
    service = make_service(seeded, adapter)
    service._adapters["target"] = target
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    first = await service.transfer_runtime(
        session, "target", actor="test", request_id="xfer-1"
    )
    epoch = first.lease_epoch
    second = await service.transfer_runtime(
        first, "target", actor="test", request_id="xfer-1"
    )

    assert first.owner_machine_id == "target"
    assert first.runtime_session_id == "ses_imported"
    assert second.lease_epoch == epoch
    assert seeded.query(Event).filter(Event.event_type == "session.transfer_completed").count() == 1


@pytest.mark.asyncio
async def test_transfer_seeds_history_without_message_events(seeded):
    adapter = FakeAdapter()
    adapter.permissions = []
    target = FakeAdapter()
    service = make_service(seeded, adapter)
    service._adapters["target"] = target
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    transferred = await service.transfer_runtime(
        session, "target", actor="test", request_id="xfer-history"
    )

    messages = (
        seeded.query(SessionMessage)
        .filter(SessionMessage.logical_session_id == transferred.id)
        .all()
    )
    assert len(messages) == 2
    assert (
        seeded.query(Event)
        .filter(Event.event_type == "session.message_added")
        .count()
        == 0
    )


@pytest.mark.asyncio
async def test_transfer_blocks_when_target_lacks_model(seeded):
    class MissingModelAdapter(FakeAdapter):
        async def list_model_details(self):
            return [{"id": "other-model", "providerID": "prov-1", "enabled": True}]

    source = FakeAdapter()
    source.permissions = []
    service = make_service(seeded, source)
    service._adapters["target"] = MissingModelAdapter()
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    with pytest.raises(ValueError, match="is not available on target"):
        await service.transfer_runtime(
            session, "target", actor="test", request_id="xfer-model"
        )

    assert source.interrupted == 0
    assert session.owner_machine_id == "laptop"


@pytest.mark.asyncio
async def test_transfer_redacts_secrets_and_resolves_for_target(seeded, tmp_path):
    secret = "sk-" + "a" * 40

    class LeakyAdapter(FakeAdapter):
        async def export_session(self, session_id):
            return {
                "info": {"id": session_id},
                "messages": [{"id": "m", "type": "user", "text": secret}],
            }

    class CapturingAdapter(FakeAdapter):
        def __init__(self):
            super().__init__()
            self.imported = None

        async def import_session(self, data, project_dir):
            self.imported = data
            return "ses_imported"

    target = CapturingAdapter()
    source = LeakyAdapter()
    source.permissions = []
    service = make_service(seeded, source)
    service.credentials = CredentialManager(fallback_dir=tmp_path)
    service._adapters["target"] = target
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    transferred = await service.transfer_runtime(
        session, "target", actor="test", request_id="xfer-secret"
    )

    assert transferred.owner_machine_id == "target"
    assert secret in json.dumps(target.imported)
    redacted_event = (
        seeded.query(Event)
        .filter(Event.event_type == "session.secrets_redacted")
        .one()
    )
    assert redacted_event.payload["count"] == 1
    assert seeded.query(Event).filter(Event.event_type == "session.transfer_failed").count() == 0


@pytest.mark.asyncio
async def test_expired_permission_is_auto_denied(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.add(
        PermissionRequest(
            logical_session_id=session.id,
            runtime_permission_id="per_1",
            action="shell",
            resources=[],
            status="pending",
            expires_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        )
    )
    seeded.commit()

    await service.sync_session(session)

    permission = seeded.query(PermissionRequest).first()
    assert permission.status == "expired"
    assert ("per_1", False, False) in adapter.permission_decisions
    assert seeded.query(Event).filter(Event.event_type == "session.permission_resolved").count() >= 1


@pytest.mark.asyncio
async def test_complete_sets_completed_status(seeded):
    adapter = FakeAdapter()
    service = make_service(seeded, adapter)
    session = seeded.query(LogicalSession).first()
    session.runtime_session_id = "ses_fake"
    seeded.commit()

    result = await service.complete(session, actor="test", request_id="complete-1")

    assert result.status == SessionStatus.COMPLETED
    assert result.completed_at is not None
    assert seeded.query(Event).filter(Event.event_type == "session.status_changed").count() >= 1
