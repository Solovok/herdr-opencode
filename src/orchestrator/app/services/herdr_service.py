"""Client and orchestration helpers for the per-machine Herdr helper."""

from __future__ import annotations

import base64
from typing import Any, Dict, Optional

import httpx
from sqlalchemy.orm import Session

from credentials.manager import CredentialManager
from app.core.logging import get_logger
from app.models.core import LogicalSession, Machine

logger = get_logger(__name__)


class HerdrNotConfiguredError(Exception):
    """Machine has no Herdr helper endpoint or token."""


class HerdrHelperClient:
    def __init__(self, base_url: str, token: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def _request(self, method: str, path: str, timeout: Optional[float] = None, **kwargs: Any) -> Any:
        async with httpx.AsyncClient(timeout=timeout or self.timeout) as client:
            response = await client.request(
                method,
                f"{self.base_url}{path}",
                headers=self._headers(),
                **kwargs,
            )
        if response.status_code >= 400:
            detail = response.text[:500]
            try:
                payload = response.json()
                if isinstance(payload, dict) and isinstance(payload.get("error"), str):
                    detail = payload["error"]
            except Exception:  # noqa: BLE001 - keep raw text when not JSON
                pass
            raise RuntimeError(
                f"Herdr helper {method} {path} failed ({response.status_code}): {detail}"
            )
        return response.json()

    async def panes(self) -> Dict[str, Any]:
        return await self._request("GET", "/panes")

    async def open_pane(
        self, label: str, cwd: str, runtime_session_id: str
    ) -> Dict[str, Any]:
        return await self._request(
            "POST",
            "/panes/open",
            json={"label": label, "cwd": cwd, "runtime_session_id": runtime_session_id},
        )

    async def close_pane(self, pane_id: str, workspace_id: Optional[str] = None) -> Any:
        return await self._request(
            "POST",
            f"/panes/{pane_id}/close",
            json={"workspace_id": workspace_id},
        )

    async def start_agent(
        self,
        pane_id: str,
        runtime_session_id: str,
        cwd: str,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        body = {
            "runtime_session_id": runtime_session_id,
            "cwd": cwd,
        }
        if name:
            body["name"] = name
        return await self._request(
            "POST", f"/panes/{pane_id}/agent/start", json=body
        )

    async def send(self, pane_id: str, text: str) -> Any:
        return await self._request("POST", f"/panes/{pane_id}/send", json={"text": text})

    async def output(self, pane_id: str, lines: int = 100) -> Any:
        return await self._request(
            "GET", f"/panes/{pane_id}/output", params={"lines": lines}
        )

    async def ensure_dir(self, path: str) -> Any:
        return await self._request("POST", "/fs/ensure-dir", json={"path": path})

    async def write_inbox(
        self, session_id: str, name: str, data: bytes
    ) -> Dict[str, Any]:
        """Deliver an owner file into the machine's per-session inbox."""
        return await self._request(
            "POST",
            "/fs/inbox-write",
            timeout=120.0,
            json={
                "session_id": session_id,
                "name": name,
                "data": base64.b64encode(data).decode("ascii"),
            },
        )

    async def git_status(self, path: str) -> Dict[str, Any]:
        return await self._request("POST", "/git/status", json={"path": path})

    async def git_sync(
        self, path: str, commit: str, remote: str = "", fetch_url: str = ""
    ) -> Dict[str, Any]:
        return await self._request(
            "POST",
            "/git/sync",
            timeout=240.0,
            json={
                "path": path,
                "commit": commit,
                "remote": remote,
                "fetch_url": fetch_url,
            },
        )


class HerdrService:
    """Machine lookup and session/pane binding."""

    def __init__(self, db: Session):
        self.db = db
        self.credentials = CredentialManager()

    def get_client(self, machine_id: str) -> HerdrHelperClient:
        machine = self.db.query(Machine).filter(Machine.id == machine_id).first()
        if not machine:
            raise HerdrNotConfiguredError(f"Machine {machine_id} not found")
        if not machine.helper_api_url or not machine.helper_credential_key:
            raise HerdrNotConfiguredError(
                f"Machine {machine_id} has no Herdr helper configured"
            )
        token = self.credentials.get(
            machine.helper_credential_type or "encrypted_file",
            machine.helper_credential_key,
        )
        if not token:
            raise HerdrNotConfiguredError(
                f"Herdr helper credential for {machine_id} is missing"
            )
        return HerdrHelperClient(machine.helper_api_url, token)

    async def ensure_dir(self, machine_id: str, path: str) -> None:
        if not path:
            return
        await self.get_client(machine_id).ensure_dir(path)

    async def git_status(self, machine_id: str, path: str) -> Dict[str, Any]:
        return await self.get_client(machine_id).git_status(path)

    async def git_sync(
        self, machine_id: str, path: str, commit: str, remote: str = "", fetch_url: str = ""
    ) -> Dict[str, Any]:
        return await self.get_client(machine_id).git_sync(
            path, commit, remote, fetch_url
        )

    async def start_agent(
        self,
        machine_id: str,
        pane_id: str,
        runtime_session_id: str,
        cwd: str,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        return await self.get_client(machine_id).start_agent(
            pane_id, runtime_session_id, cwd, name
        )

    async def open_session_pane(self, session: LogicalSession) -> Dict[str, Any]:
        if not session.herdr_pane_id:
            result = await self.get_client(session.owner_machine_id).open_pane(
                label=f"{session.project_id} / {session.id[-8:]}",
                cwd=session.working_dir or "/",
                runtime_session_id=session.runtime_session_id or "",
            )
            session.herdr_workspace_id = result.get("workspace_id")
            session.herdr_pane_id = result.get("pane_id")
            session.herdr_machine_id = session.owner_machine_id
            self.db.commit()
            return result
        return {
            "workspace_id": session.herdr_workspace_id,
            "pane_id": session.herdr_pane_id,
        }

    async def close_session_pane(self, session: LogicalSession) -> None:
        if not session.herdr_pane_id:
            return
        try:
            await self.get_client(
                session.herdr_machine_id or session.owner_machine_id
            ).close_pane(session.herdr_pane_id, session.herdr_workspace_id)
        finally:
            session.herdr_pane_id = None
            session.herdr_workspace_id = None
            session.herdr_machine_id = None
            self.db.commit()

    async def panes(self, machine_id: str) -> Dict[str, Any]:
        return await self.get_client(machine_id).panes()
