"""HTTP client for the Orchestrator REST API."""

import asyncio
import json
from typing import Any, Optional
from urllib.parse import urljoin

import httpx
from structlog import get_logger

from .models import (
    BudgetResponse,
    BudgetStatusResponse,
    CreateBudgetRequest,
    CreateSessionRequest,
    EventListResponse,
    MachineResponse,
    MessageRequest,
    PermissionDecisionRequest,
    PermissionResponse,
    ProjectResponse,
    QuotaStatusResponse,
    SessionActionRequest,
    SessionMessageResponse,
    SessionResponse,
    SessionSyncResponse,
    TransferRequest,
    UsageRecordResponse,
    UsageSummaryResponse,
)

logger = get_logger(__name__)


class OrchestratorAPIError(Exception):
    """Orchestrator API error."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        details: Optional[dict] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.details = details or {}


class OrchestratorClient:
    """HTTP client for the Orchestrator REST API with retry logic."""

    def __init__(
        self,
        api_url: str,
        timeout: int = 30,
        max_attempts: int = 3,
        backoff_factor: float = 2.0,
    ):
        self.api_url = api_url.rstrip("/") + "/api/v1"
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.backoff_factor = backoff_factor
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
        )
        # Long-lived SSE connections must not consume the regular API pool.
        self.stream_client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, read=45.0),
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=50, max_keepalive_connections=20
            ),
        )

    async def close(self) -> None:
        await self.client.aclose()
        await self.stream_client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = urljoin(self.api_url + "/", path.lstrip("/"))

        for attempt in range(1, self.max_attempts + 1):
            try:
                response = await self.client.request(method, url, **kwargs)

                if response.status_code < 400:
                    return response

                if 400 <= response.status_code < 500:
                    details: dict = {}
                    try:
                        error_data = response.json()
                        detail = error_data.get("detail", response.text)
                        if isinstance(detail, dict):
                            message = detail.get("message") or str(detail)
                            details = detail
                        else:
                            message = detail
                            details = (
                                error_data if isinstance(error_data, dict) else {}
                            )
                    except Exception:
                        message = response.text

                    raise OrchestratorAPIError(
                        message=str(message),
                        status_code=response.status_code,
                        details=details,
                    )

                if attempt < self.max_attempts:
                    wait_time = self.backoff_factor ** (attempt - 1)
                    logger.warning(
                        "orchestrator_api_error_retry",
                        status_code=response.status_code,
                        attempt=attempt,
                        max_attempts=self.max_attempts,
                        wait_time=wait_time,
                    )
                    await asyncio.sleep(wait_time)
                    continue

                raise OrchestratorAPIError(
                    message=f"API error after {self.max_attempts} attempts",
                    status_code=response.status_code,
                )

            except httpx.RequestError as exc:
                if attempt < self.max_attempts:
                    wait_time = self.backoff_factor ** (attempt - 1)
                    logger.warning(
                        "orchestrator_api_network_error_retry",
                        error=str(exc),
                        attempt=attempt,
                        max_attempts=self.max_attempts,
                        wait_time=wait_time,
                    )
                    await asyncio.sleep(wait_time)
                    continue

                raise OrchestratorAPIError(
                    message=f"Network error after {self.max_attempts} attempts: {exc}",
                )

        raise OrchestratorAPIError("Unexpected retry logic error")

    # Health

    async def health_check(self) -> dict[str, Any]:
        response = await self._request("GET", "/health")
        return response.json()

    async def get_snapshot(self) -> dict[str, Any]:
        """Return active sessions and pending permissions for reconnect."""
        response = await self._request("GET", "/snapshot")
        return response.json()

    # Projects

    async def list_projects(self) -> list[ProjectResponse]:
        response = await self._request("GET", "/projects")
        return [ProjectResponse(**item) for item in response.json()]

    async def get_project(self, project_id: str) -> ProjectResponse:
        response = await self._request("GET", f"/projects/{project_id}")
        return ProjectResponse(**response.json())

    async def create_project(self, request) -> ProjectResponse:
        response = await self._request(
            "POST", "/projects", json=request.model_dump(exclude_none=True)
        )
        return ProjectResponse(**response.json())

    async def update_project(self, project_id: str, request) -> ProjectResponse:
        response = await self._request(
            "PATCH",
            f"/projects/{project_id}",
            json=request.model_dump(exclude_none=True),
        )
        return ProjectResponse(**response.json())

    # Machines

    async def list_machines(self) -> list[MachineResponse]:
        response = await self._request("GET", "/machines")
        return [MachineResponse(**item) for item in response.json()]

    async def get_machine(self, machine_id: str) -> MachineResponse:
        response = await self._request("GET", f"/machines/{machine_id}")
        return MachineResponse(**response.json())

    async def get_machine_models(self, machine_id: str) -> list[dict[str, Any]]:
        response = await self._request("GET", f"/machines/{machine_id}/models")
        return response.json()

    async def get_machine_providers(self, machine_id: str) -> list[dict[str, Any]]:
        response = await self._request("GET", f"/machines/{machine_id}/providers")
        return response.json()

    async def get_machine_auth(self, machine_id: str) -> list[dict[str, Any]]:
        response = await self._request("GET", f"/machines/{machine_id}/auth")
        return response.json()

    async def activate_machine_credential(
        self, machine_id: str, credential_id: str
    ) -> dict[str, Any]:
        response = await self._request(
            "POST", f"/machines/{machine_id}/auth/{credential_id}/activate"
        )
        return response.json()

    async def get_machine_runtime_status(self, machine_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/machines/{machine_id}/runtime/status")
        return response.json()

    # Sessions

    async def list_sessions(
        self,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        status: Optional[str] = None,
        include_archived: bool = False,
    ) -> list[SessionResponse]:
        params: dict[str, Any] = {}
        if project_id:
            params["project_id"] = project_id
        if machine_id:
            params["owner_machine_id"] = machine_id
        if status:
            params["status"] = status
        if include_archived:
            params["include_archived"] = "true"

        response = await self._request("GET", "/sessions", params=params)
        return [SessionResponse(**item) for item in response.json()]

    async def get_session(self, session_id: str) -> SessionResponse:
        response = await self._request("GET", f"/sessions/{session_id}")
        return SessionResponse(**response.json())

    async def create_session(self, request: CreateSessionRequest) -> SessionResponse:
        response = await self._request(
            "POST", "/sessions", json=request.model_dump(exclude_none=True)
        )
        return SessionResponse(**response.json())

    async def pause_session(self, session_id: str, request_id: str) -> SessionResponse:
        payload = SessionActionRequest(request_id=request_id)
        response = await self._request(
            "POST", f"/sessions/{session_id}/pause", json=payload.model_dump()
        )
        return SessionResponse(**response.json())

    async def resume_session(self, session_id: str, request_id: str) -> SessionResponse:
        payload = SessionActionRequest(request_id=request_id)
        response = await self._request(
            "POST", f"/sessions/{session_id}/resume", json=payload.model_dump()
        )
        return SessionResponse(**response.json())

    async def stop_session(self, session_id: str, request_id: str) -> SessionResponse:
        payload = SessionActionRequest(request_id=request_id)
        response = await self._request(
            "POST", f"/sessions/{session_id}/stop", json=payload.model_dump()
        )
        return SessionResponse(**response.json())

    async def complete_session(
        self, session_id: str, request_id: str
    ) -> SessionResponse:
        """Mark a session as completed."""
        payload = SessionActionRequest(request_id=request_id)
        response = await self._request(
            "POST", f"/sessions/{session_id}/complete", json=payload.model_dump()
        )
        return SessionResponse(**response.json())

    async def send_message(
        self,
        session_id: str,
        text: str,
        request_id: Optional[str] = None,
        actor: str = "telegram",
    ) -> SessionMessageResponse:
        payload = MessageRequest(text=text, request_id=request_id, actor=actor)
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/messages",
            json=payload.model_dump(exclude_none=True),
        )
        return SessionMessageResponse(**response.json())

    async def upload_session_file(
        self, session_id: str, name: str, content: bytes
    ) -> dict:
        """Upload an inbound owner file as raw bytes (name in the query)."""
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/files",
            params={"name": name},
            content=content,
            headers={"Content-Type": "application/octet-stream"},
            timeout=120.0,
        )
        return response.json()

    async def download_file(self, token: str) -> bytes:
        """Fetch a file staged by a session for the owner."""
        response = await self._request("GET", f"/files/{token}", timeout=120.0)
        return response.content

    async def list_messages(
        self, session_id: str, limit: int = 20, refresh: bool = True
    ) -> list[SessionMessageResponse]:
        response = await self._request(
            "GET",
            f"/sessions/{session_id}/messages",
            params={"limit": limit, "refresh": str(refresh).lower()},
        )
        return [SessionMessageResponse(**item) for item in response.json()]

    async def list_permissions(
        self, session_id: str, status: Optional[str] = None
    ) -> list[PermissionResponse]:
        params = {"status": status} if status else {}
        response = await self._request(
            "GET", f"/sessions/{session_id}/permissions", params=params
        )
        return [PermissionResponse(**item) for item in response.json()]

    async def decide_permission(
        self,
        session_id: str,
        permission_id: str,
        approved: bool,
        always: bool = False,
        request_id: Optional[str] = None,
        actor: str = "telegram",
    ) -> PermissionResponse:
        payload = PermissionDecisionRequest(
            approved=approved, always=always, request_id=request_id, actor=actor
        )
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/permissions/{permission_id}",
            json=payload.model_dump(exclude_none=True),
        )
        return PermissionResponse(**response.json())

    async def get_permission_by_runtime_id(
        self, permission_id: str
    ) -> PermissionResponse:
        response = await self._request("GET", f"/permissions/{permission_id}")
        return PermissionResponse(**response.json())

    async def decide_permission_by_runtime_id(
        self,
        permission_id: str,
        approved: bool,
        always: bool = False,
        request_id: Optional[str] = None,
        actor: str = "telegram",
    ) -> PermissionResponse:
        payload = PermissionDecisionRequest(
            approved=approved, always=always, request_id=request_id, actor=actor
        )
        response = await self._request(
            "POST",
            f"/permissions/{permission_id}",
            json=payload.model_dump(exclude_none=True),
        )
        return PermissionResponse(**response.json())

    async def list_forms(
        self, session_id: str, best_effort: bool = False
    ) -> list[dict[str, Any]]:
        params = {"best_effort": "true"} if best_effort else {}
        response = await self._request(
            "GET", f"/sessions/{session_id}/forms", params=params
        )
        return response.json()

    async def reply_form(
        self, session_id: str, form_id: str, answer: dict[str, Any]
    ) -> dict[str, Any]:
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/forms/{form_id}",
            json={"answer": answer},
        )
        return response.json()

    async def activate_session(
        self, session_id: str, target_machine_id: str, request_id: str
    ) -> SessionResponse:
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/activate",
            json={"request_id": request_id, "target_machine_id": target_machine_id},
        )
        return SessionResponse(**response.json())

    async def open_session_pane(self, session_id: str) -> dict[str, Any]:
        response = await self._request("POST", f"/sessions/{session_id}/herdr/open")
        return response.json()

    async def import_panes(self) -> list[dict[str, Any]]:
        response = await self._request("POST", "/import/panes")
        return response.json()

    async def list_herdr_panes(self, machine_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/machines/{machine_id}/herdr/panes")
        return response.json()

    async def read_herdr_pane(
        self, machine_id: str, pane_id: str, lines: int = 100
    ) -> dict[str, Any]:
        response = await self._request(
            "GET",
            f"/machines/{machine_id}/herdr/panes/{pane_id}/output",
            params={"lines": lines},
        )
        return response.json()

    async def send_herdr_pane(
        self, machine_id: str, pane_id: str, text: str
    ) -> dict[str, Any]:
        response = await self._request(
            "POST",
            f"/machines/{machine_id}/herdr/panes/{pane_id}/send",
            json={"text": text},
        )
        return response.json()

    async def archive_session(self, session_id: str) -> SessionResponse:
        response = await self._request("POST", f"/sessions/{session_id}/archive")
        return SessionResponse(**response.json())

    async def unarchive_session(self, session_id: str) -> SessionResponse:
        response = await self._request("POST", f"/sessions/{session_id}/unarchive")
        return SessionResponse(**response.json())

    async def sync_session(self, session_id: str) -> SessionSyncResponse:
        response = await self._request("POST", f"/sessions/{session_id}/sync")
        return SessionSyncResponse(**response.json())

    async def transfer_session(
        self,
        session_id: str,
        target_machine_id: str,
        request_id: str,
        transfer_runtime: bool = True,
        working_dir: Optional[str] = None,
    ) -> SessionResponse:
        payload = TransferRequest(
            request_id=request_id,
            target_machine_id=target_machine_id,
            transfer_runtime=transfer_runtime,
            working_dir=working_dir,
        )
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/transfer",
            json=payload.model_dump(exclude_none=True),
        )
        return SessionResponse(**response.json())

    async def defer_transfer(
        self,
        session_id: str,
        target_machine_id: str,
        request_id: str,
        working_dir: Optional[str] = None,
        auto_restore: Optional[bool] = None,
    ) -> dict[str, Any]:
        payload = {
            "request_id": request_id,
            "target_machine_id": target_machine_id,
        }
        if working_dir:
            payload["working_dir"] = working_dir
        if auto_restore is not None:
            payload["auto_restore"] = auto_restore
        response = await self._request(
            "POST",
            f"/sessions/{session_id}/deferred-transfer",
            json=payload,
        )
        return response.json()

    async def get_deferred_restore(self, session_id: str) -> dict[str, Any]:
        response = await self._request(
            "GET", f"/sessions/{session_id}/deferred-restore"
        )
        return response.json()

    async def cancel_deferred_restore(self, session_id: str) -> dict[str, Any]:
        response = await self._request(
            "POST", f"/sessions/{session_id}/deferred-restore/cancel"
        )
        return response.json()

    async def retry_deferred_restore(self, session_id: str) -> dict[str, Any]:
        response = await self._request(
            "POST", f"/sessions/{session_id}/deferred-restore/retry"
        )
        return response.json()

    async def get_session_diff(self, session_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/sessions/{session_id}/diff")
        return response.json()

    # Events

    async def get_events(
        self,
        cursor: Optional[str] = None,
        limit: int = 100,
        cursor_event_id: Optional[str] = None,
    ) -> tuple[list[dict[str, Any]], Optional[str]]:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        if cursor_event_id:
            params["cursor_event_id"] = cursor_event_id
        response = await self._request("GET", "/events", params=params)
        data = EventListResponse(**response.json())
        return ([event.model_dump() for event in data.events], data.cursor)

    async def stream_session(self, session_id: str):
        """Yield normalized SSE events for one session."""
        url = urljoin(self.api_url + "/", f"sessions/{session_id}/stream")
        async with self.stream_client.stream(
            "GET",
            url,
            timeout=httpx.Timeout(self.timeout, read=45.0),
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode(errors="replace")
                raise OrchestratorAPIError(
                    f"Stream error {response.status_code}: {body[:300]}",
                    status_code=response.status_code,
                )
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    yield json.loads(payload)
                except ValueError:
                    logger.warning(
                        "orchestrator_stream_bad_json", payload=payload[:200]
                    )

    # Usage & budgets

    async def get_usage_records(
        self,
        account_id: Optional[str] = None,
        session_id: Optional[str] = None,
        days: int = 7,
    ) -> list[UsageRecordResponse]:
        params: dict[str, Any] = {"days": days}
        if account_id:
            params["account_id"] = account_id
        if session_id:
            params["session_id"] = session_id
        response = await self._request("GET", "/usage/records", params=params)
        return [UsageRecordResponse(**item) for item in response.json()]

    async def get_usage_summary(self, days: int = 7) -> UsageSummaryResponse:
        response = await self._request("GET", "/usage/summary", params={"days": days})
        return UsageSummaryResponse(**response.json())

    async def list_budgets(self) -> list[BudgetResponse]:
        response = await self._request("GET", "/usage/budgets")
        return [BudgetResponse(**item) for item in response.json()]

    async def list_providers(self) -> list[dict[str, Any]]:
        response = await self._request("GET", "/providers")
        return response.json()

    async def get_budget(self, budget_id: str) -> BudgetResponse:
        response = await self._request("GET", f"/usage/budgets/{budget_id}")
        return BudgetResponse(**response.json())

    async def get_budget_status(self, budget_id: str) -> BudgetStatusResponse:
        response = await self._request("GET", f"/usage/budgets/{budget_id}/status")
        return BudgetStatusResponse(**response.json())

    async def create_budget(self, request: CreateBudgetRequest) -> BudgetResponse:
        response = await self._request(
            "POST", "/usage/budgets", json=request.model_dump(exclude_none=True)
        )
        return BudgetResponse(**response.json())

    async def get_quota(self, account_id: str) -> QuotaStatusResponse:
        response = await self._request("GET", f"/usage/quotas/{account_id}")
        return QuotaStatusResponse(**response.json())
