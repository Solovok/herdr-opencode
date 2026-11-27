"""Contract-style tests for the Orchestrator API client.

The URLs and payloads mirror the real FastAPI schemas under
``src/orchestrator/app/schemas``.
"""

from datetime import datetime, timezone

import pytest

from gateway.client import OrchestratorAPIError, OrchestratorClient
from gateway.client.models import SessionStatus

BASE = "http://localhost:8000/api/v1"
NOW = "2026-10-26T00:00:00+00:00"


def session_json(**overrides):
    data = {
        "id": "sess-1",
        "project_id": "proj-1",
        "status": "running",
        "owner_machine_id": "laptop",
        "lease_epoch": 1,
        "runtime_type": "opencode",
        "runtime_session_id": "ses_abc",
        "working_dir": "/tmp/project",
        "backend_id": None,
        "provider_id": "prov",
        "account_id": None,
        "model_id": "model-1",
        "transfer_id": None,
        "transfer_target": None,
        "transfer_initiator": None,
        "transfer_start_time": None,
        "created_at": NOW,
        "updated_at": None,
        "last_heartbeat_at": None,
        "completed_at": None,
    }
    data.update(overrides)
    return data


def budget_json(**overrides):
    data = {
        "id": "budget-1",
        "name": "Monthly",
        "description": None,
        "budget_type": "project",
        "resource_type": "cost",
        "period": "month",
        "period_start": None,
        "period_end": None,
        "limit_amount": 50.0,
        "currency": "USD",
        "soft_threshold_percent": 80,
        "hard_threshold_percent": 95,
        "project_id": "proj-1",
        "account_id": None,
        "session_id": None,
        "is_active": True,
        "created_at": NOW,
        "updated_at": None,
    }
    data.update(overrides)
    return data


@pytest.mark.asyncio
class TestOrchestratorClient:
    async def test_health(self, httpx_mock):
        httpx_mock.add_response(url=f"{BASE}/health", json={"status": "ok"})
        client = OrchestratorClient("http://localhost:8000")
        assert (await client.health_check())["status"] == "ok"
        await client.close()

    async def test_list_sessions(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions", method="GET", json=[session_json()]
        )
        client = OrchestratorClient("http://localhost:8000")
        sessions = await client.list_sessions()
        assert len(sessions) == 1
        assert sessions[0].status == SessionStatus.RUNNING
        assert sessions[0].working_dir == "/tmp/project"
        await client.close()

    async def test_list_sessions_uses_owner_machine_param(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions?owner_machine_id=laptop", method="GET", json=[]
        )
        client = OrchestratorClient("http://localhost:8000")
        assert await client.list_sessions(machine_id="laptop") == []
        await client.close()

    async def test_get_session(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions/sess-1", method="GET", json=session_json()
        )
        client = OrchestratorClient("http://localhost:8000")
        session = await client.get_session("sess-1")
        assert session.id == "sess-1"
        await client.close()

    async def test_pause_session(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions/sess-1/pause",
            method="POST",
            json=session_json(status="paused"),
        )
        client = OrchestratorClient("http://localhost:8000")
        result = await client.pause_session("sess-1", request_id="req-1")
        assert result.status == SessionStatus.PAUSED
        await client.close()

    async def test_send_message(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions/sess-1/messages",
            method="POST",
            json={
                "id": 10,
                "role": "user",
                "text": "hello",
                "runtime_message_id": "msg_1",
                "source": "telegram",
                "created_at": NOW,
            },
        )
        client = OrchestratorClient("http://localhost:8000")
        message = await client.send_message("sess-1", "hello")
        assert message.id == 10
        assert message.text == "hello"
        await client.close()

    async def test_list_messages(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions/sess-1/messages?limit=5&refresh=true",
            method="GET",
            json=[
                {
                    "id": 1,
                    "role": "assistant",
                    "text": "done",
                    "runtime_message_id": "msg_1",
                    "source": "runtime",
                    "created_at": NOW,
                }
            ],
        )
        client = OrchestratorClient("http://localhost:8000")
        messages = await client.list_messages("sess-1", limit=5)
        assert messages[0].role == "assistant"
        await client.close()

    async def test_decide_permission(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/permissions/per_1",
            method="POST",
            json={
                "id": 1,
                "logical_session_id": "sess-1",
                "runtime_permission_id": "per_1",
                "action": "shell",
                "resources": ["echo ok"],
                "status": "approved",
                "requested_at": NOW,
                "resolved_at": NOW,
                "expires_at": None,
            },
        )
        client = OrchestratorClient("http://localhost:8000")
        result = await client.decide_permission_by_runtime_id("per_1", approved=True)
        assert result.status == "approved"
        await client.close()

    async def test_get_events(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/events?limit=50",
            method="GET",
            json={
                "events": [
                    {
                        "event_id": "evt-1",
                        "logical_session_id": "sess-1",
                        "sequence": 1,
                        "event_type": "session.created",
                        "payload": {"session_id": "sess-1"},
                        "timestamp": NOW,
                    }
                ],
                "cursor": NOW,
            },
        )
        client = OrchestratorClient("http://localhost:8000")
        events, cursor = await client.get_events(limit=50)
        assert events[0]["event_id"] == "evt-1"
        assert cursor == NOW
        await client.close()

    async def test_get_budget_and_status(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/usage/budgets/budget-1", method="GET", json=budget_json()
        )
        httpx_mock.add_response(
            url=f"{BASE}/usage/budgets/budget-1/status",
            method="GET",
            json={
                "budget": budget_json(),
                "spent_amount": 10.0,
                "reserved_amount": 0.0,
                "remaining_amount": 40.0,
                "percent_used": 20,
                "is_soft_threshold_exceeded": False,
                "is_hard_threshold_exceeded": False,
                "last_checked_at": NOW,
            },
        )
        client = OrchestratorClient("http://localhost:8000")
        budget = await client.get_budget("budget-1")
        status = await client.get_budget_status("budget-1")
        assert budget.limit_amount == 50.0
        assert status.percent_used == 20
        await client.close()

    async def test_usage_summary(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/usage/summary?days=7",
            method="GET",
            json={
                "total_tokens": 100,
                "total_cost": "0.5",
                "currency": "USD",
                "total_requests": 2,
                "period_start": None,
                "period_end": None,
                "by_provider": {"prov": {"cost": "0.5", "tokens": 100, "requests": 2}},
                "by_model": {},
            },
        )
        client = OrchestratorClient("http://localhost:8000")
        summary = await client.get_usage_summary(days=7)
        assert summary.total_tokens == 100
        assert summary.total_cost == 0.5
        await client.close()

    async def test_client_error_is_not_retried(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/sessions/missing", method="GET", status_code=404,
            json={"detail": "Session not found"},
        )
        client = OrchestratorClient("http://localhost:8000", max_attempts=3)
        with pytest.raises(OrchestratorAPIError) as exc:
            await client.get_session("missing")
        assert exc.value.status_code == 404
        assert len(httpx_mock.get_requests()) == 1
        await client.close()

    async def test_server_error_is_retried(self, httpx_mock):
        httpx_mock.add_response(
            url=f"{BASE}/health", method="GET", status_code=500, json={}
        )
        httpx_mock.add_response(url=f"{BASE}/health", method="GET", json={"status": "ok"})
        client = OrchestratorClient(
            "http://localhost:8000", max_attempts=2, backoff_factor=0.01
        )
        assert (await client.health_check())["status"] == "ok"
        assert len(httpx_mock.get_requests()) == 2
        await client.close()


@pytest.mark.asyncio
async def test_get_snapshot(httpx_mock):
    httpx_mock.add_response(
        url=f"{BASE}/snapshot",
        method="GET",
        json={
            "generated_at": NOW,
            "sessions": [session_json()],
            "permissions": [
                {
                    "id": 1,
                    "logical_session_id": "sess-1",
                    "runtime_permission_id": "per_1",
                    "action": "shell",
                    "resources": ["echo hi"],
                    "status": "pending",
                    "requested_at": NOW,
                    "resolved_at": None,
                    "expires_at": NOW,
                }
            ],
        },
    )
    client = OrchestratorClient("http://localhost:8000")
    snapshot = await client.get_snapshot()
    assert len(snapshot["sessions"]) == 1
    assert snapshot["permissions"][0]["runtime_permission_id"] == "per_1"
    await client.close()


@pytest.mark.asyncio
async def test_structured_target_unreachable_detail_is_preserved(httpx_mock):
    httpx_mock.add_response(
        url=f"{BASE}/sessions/sess-1/transfer",
        method="POST",
        status_code=409,
        json={
            "detail": {
                "code": "target_unreachable",
                "message": "Herdr helper on desktop is unreachable",
                "target_machine_id": "desktop",
            }
        },
    )
    client = OrchestratorClient("http://localhost:8000")
    with pytest.raises(OrchestratorAPIError) as exc:
        await client.transfer_session("sess-1", "desktop", "req-1")

    assert exc.value.details["code"] == "target_unreachable"
    assert exc.value.details["target_machine_id"] == "desktop"
    assert "unreachable" in str(exc.value)
    await client.close()


@pytest.mark.asyncio
async def test_deferred_transfer_lifecycle_calls(httpx_mock):
    httpx_mock.add_response(
        url=f"{BASE}/sessions/sess-1/deferred-transfer",
        method="POST",
        json={
            "session": session_json(id="sess-1"),
            "deferred_restore": {"id": "intent-1", "auto_restore": True},
            "snapshot_id": "snap-1",
        },
    )
    httpx_mock.add_response(
        url=f"{BASE}/sessions/sess-1/deferred-restore",
        method="GET",
        json={"id": "intent-1", "state": "pending"},
    )
    httpx_mock.add_response(
        url=f"{BASE}/sessions/sess-1/deferred-restore/cancel",
        method="POST",
        json={"id": "intent-1", "state": "cancelled"},
    )
    httpx_mock.add_response(
        url=f"{BASE}/sessions/sess-1/deferred-restore/retry",
        method="POST",
        json={"id": "intent-1", "state": "pending"},
    )

    client = OrchestratorClient("http://localhost:8000")
    created = await client.defer_transfer(
        "sess-1", "desktop", "req-1", working_dir="/tmp/proj", auto_restore=True
    )
    assert created["deferred_restore"]["auto_restore"] is True

    status = await client.get_deferred_restore("sess-1")
    assert status["state"] == "pending"

    cancelled = await client.cancel_deferred_restore("sess-1")
    assert cancelled["state"] == "cancelled"

    retried = await client.retry_deferred_restore("sess-1")
    assert retried["state"] == "pending"

    await client.close()
