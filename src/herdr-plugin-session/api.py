"""Minimal HTTP client for the Herdr orchestrator (stdlib only)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

DEFAULT_ORCHESTRATOR_URL = "http://192.0.2.10:8000/api/v1"


class ApiError(Exception):
    """Orchestrator returned an error or is unreachable."""

    def __init__(self, message: str, status: int = 0, details: Optional[dict] = None):
        super().__init__(message)
        self.status = status
        self.details = details or {}

    @property
    def code(self) -> Optional[str]:
        return self.details.get("code")


def _error_message(detail: Any, fallback: str) -> str:
    if isinstance(detail, str) and detail.strip():
        return detail
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("detail")
        if isinstance(message, str) and message.strip():
            return message
    return fallback


def load_config() -> dict:
    """Load plugin config from HERDR_PLUGIN_CONFIG_DIR/config.json."""
    defaults = {
        "orchestrator_url": os.environ.get(
            "HERDR_ORCHESTRATOR_URL", DEFAULT_ORCHESTRATOR_URL
        ),
        "auto_restore": True,
        "timeout_seconds": 15,
        # Pane ids are only unique per Herdr machine/session. The popup runs
        # on one machine, so scope the lookup explicitly.
        "machine_id": os.environ.get("HERDR_MACHINE_ID") or None,
    }
    config_dir = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if not config_dir:
        return defaults
    path = os.path.join(config_dir, "config.json")
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
    except FileNotFoundError:
        return defaults
    except (OSError, ValueError):
        return defaults
    if not isinstance(loaded, dict):
        return defaults
    merged = dict(defaults)
    merged.update({k: v for k, v in loaded.items() if k in defaults})
    return merged


class HerdrApi:
    def __init__(self, base_url: Optional[str] = None, timeout: float = 15.0):
        self.base_url = (base_url or DEFAULT_ORCHESTRATOR_URL).rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        data = None
        headers = {"accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["content-type"] = "application/json"
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                text = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            detail: Any = text
            try:
                payload = json.loads(text)
                detail = payload.get("detail", payload)
            except ValueError:
                pass
            raise ApiError(
                _error_message(detail, f"Оркестратор вернул HTTP {exc.code}"),
                exc.code,
                detail if isinstance(detail, dict) else {},
            ) from exc
        except urllib.error.URLError as exc:
            raise ApiError(
                f"Не удалось связаться с оркестратором: {exc.reason}",
                0,
                {"code": "network_error"},
            ) from exc
        except TimeoutError as exc:
            raise ApiError(
                "Оркестратор не ответил вовремя.",
                0,
                {"code": "timeout"},
            ) from exc
        if not text:
            return None
        return json.loads(text)

    def by_pane(self, pane_id: str, machine_id: Optional[str] = None) -> dict:
        path = f"/sessions/by-pane/{urllib.parse.quote(pane_id, safe='')}"
        if machine_id:
            path += "?machine_id=" + urllib.parse.quote(machine_id, safe="")
        return self._request("GET", path)

    def by_runtime(self, runtime_session_id: str) -> dict:
        return self._request(
            "GET",
            f"/sessions/by-runtime/{urllib.parse.quote(runtime_session_id, safe='')}",
        )

    def session(self, session_id: str) -> dict:
        return self._request(
            "GET", f"/sessions/{urllib.parse.quote(session_id, safe='')}"
        )

    def sessions(self, include_archived: bool = False) -> list:
        suffix = "?include_archived=true&limit=1000" if include_archived else ""
        return self._request("GET", f"/sessions{suffix}")

    def machines(self) -> list:
        return self._request("GET", "/machines")

    def projects(self) -> list:
        return self._request("GET", "/projects")

    def transfer(self, session_id: str, target: str, request_id: str) -> dict:
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/transfer",
            {
                "request_id": request_id,
                "target_machine_id": target,
                "transfer_runtime": True,
            },
        )

    def defer_transfer(
        self,
        session_id: str,
        target: str,
        request_id: str,
        *,
        auto_restore: bool = True,
        working_dir: Optional[str] = None,
    ) -> dict:
        body = {
            "request_id": request_id,
            "target_machine_id": target,
            "auto_restore": auto_restore,
        }
        if working_dir:
            body["working_dir"] = working_dir
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/deferred-transfer",
            body,
        )

    def deferred(self, session_id: str) -> dict:
        return self._request(
            "GET",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/deferred-restore",
        )

    def cancel_deferred(self, session_id: str) -> dict:
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/deferred-restore/cancel",
        )

    def retry_deferred(self, session_id: str) -> dict:
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/deferred-restore/retry",
        )

    def activate(self, session_id: str, target: str, request_id: str) -> dict:
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/activate",
            {"request_id": request_id, "target_machine_id": target},
        )

    def archive(self, session_id: str) -> dict:
        return self._request(
            "POST",
            f"/sessions/{urllib.parse.quote(session_id, safe='')}/archive",
        )
