"""Per-machine helper for Herdr panes and filesystem operations.

Runs on each worker, bound to its Tailscale address, and is called by the
orchestrator. It deliberately has no dependency on the orchestrator package so
it can run with the system Python on both machines.

Environment:
  MACHINE_HELPER_BIND          bind address (default: Tailscale IPv4)
  MACHINE_HELPER_PORT          port (default: 49375)
  MACHINE_HELPER_TOKEN         bearer token (or use MACHINE_HELPER_TOKEN_FILE)
  MACHINE_HELPER_TOKEN_FILE    token file (default: ~/.config/herdr-helper/token)
  HERDR_BIN                    herdr executable (default: ~/.local/bin/herdr)
  OPENCODE_BIN                 opencode executable (default: ~/.opencode/bin/opencode)
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

VERSION = "0.1.0"
DEFAULT_TOKEN_FILE = Path.home() / ".config" / "herdr-helper" / "token"


def _detect_tailscale_ip() -> str:
    try:
        out = subprocess.run(
            ["tailscale", "ip", "-4"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        ip = out.stdout.strip().splitlines()[0] if out.stdout.strip() else ""
        if ip:
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def _read_token() -> str:
    token = os.getenv("MACHINE_HELPER_TOKEN", "").strip()
    if token:
        return token
    path = Path(
        os.getenv("MACHINE_HELPER_TOKEN_FILE", str(DEFAULT_TOKEN_FILE))
    ).expanduser()
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _find_bin(env_name: str, candidates: list[str]) -> str:
    value = os.getenv(env_name, "").strip()
    if value:
        return value
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.exists():
            return str(path)
        found = shutil.which(candidate)
        if found:
            return found
    return candidates[-1]


HERDR = _find_bin("HERDR_BIN", ["~/.local/bin/herdr", "herdr"])
OPENCODE = _find_bin("OPENCODE_BIN", ["~/.opencode/bin/opencode", "opencode"])
TOKEN = _read_token()


class HelperError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _run(args: list[str], timeout: int = 60, extra_env: Optional[dict[str, str]] = None) -> str:
    environment = {**os.environ, "HOME": str(Path.home())}
    if extra_env:
        environment.update(extra_env)
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=environment,
        )
    except FileNotFoundError as exc:
        raise HelperError(f"Executable not found: {args[0]}", 500) from exc
    except subprocess.TimeoutExpired as exc:
        raise HelperError(f"Command timed out: {' '.join(args[:2])}", 504) from exc

    output = (result.stdout or "").strip()
    error = (result.stderr or "").strip()
    if result.returncode != 0:
        raise HelperError(error or output or f"Command failed: {args[0]}", 502)
    return output


def _run_json(args: list[str], timeout: int = 60) -> dict[str, Any]:
    raw = _run(args, timeout=timeout)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HelperError(f"Invalid JSON from {args[0]}: {raw[:300]}", 502) from exc
    if isinstance(payload, dict) and payload.get("error"):
        error = payload["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise HelperError(message or "Herdr command failed", 502)
    return payload


def _herdr_result(payload: dict[str, Any]) -> dict[str, Any]:
    result = payload.get("result")
    return result if isinstance(result, dict) else payload


def _pane_payload() -> dict[str, Any]:
    snapshot = _herdr_result(_run_json([HERDR, "api", "snapshot"]))
    inner = snapshot.get("snapshot", snapshot)
    workspaces = _herdr_result(_run_json([HERDR, "workspace", "list"]))
    labels = {
        w.get("workspace_id"): w.get("label")
        for w in workspaces.get("workspaces", [])
        if w.get("workspace_id")
    }
    try:
        agents = _herdr_result(_run_json([HERDR, "agent", "list"])).get("agents", [])
    except HelperError:
        agents = []
    sessions_by_pane = {
        agent.get("pane_id"): (agent.get("agent_session") or {}).get("value")
        for agent in agents
        if agent.get("pane_id")
    }
    panes = []
    for pane in inner.get("panes", []):
        workspace_id = pane.get("workspace_id")
        pane_id = pane.get("pane_id")
        panes.append(
            {
                "pane_id": pane_id,
                "workspace_id": workspace_id,
                "workspace_label": labels.get(workspace_id) or workspace_id,
                "tab_id": pane.get("tab_id"),
                "title": pane.get("terminal_title_stripped")
                or pane.get("terminal_title")
                or pane_id,
                "cwd": pane.get("foreground_cwd") or pane.get("cwd"),
                "agent": pane.get("agent"),
                "agent_status": pane.get("agent_status"),
                "agent_session_id": sessions_by_pane.get(pane_id),
                "focused": bool(pane.get("focused")),
            }
        )
    return {
        "panes": panes,
        "focused_pane_id": inner.get("focused_pane_id"),
    }


def _ensure_dir(path: str) -> str:
    if not path or not path.startswith("/"):
        raise HelperError("Path must be absolute")
    normalized = os.path.normpath(path)
    if normalized == "/":
        raise HelperError("Refusing to create /")
    Path(normalized).mkdir(parents=True, exist_ok=True)
    return normalized


INBOX_ROOT = Path.home() / ".local" / "share" / "herdr-machine" / "inbox"
MAX_INBOX_BYTES = 21 * 1024 * 1024


def _safe_inbox_name(value: str) -> str:
    name = Path(value or "file").name
    cleaned = re.sub(r"[^\w. ()\[\]-]+", "_", name, flags=re.UNICODE).strip(" .")
    if cleaned in ("", ".", ".."):
        return "file"
    return cleaned[:120]


def _write_inbox(body: dict[str, Any]) -> dict[str, Any]:
    """Store an owner file for one session; the orchestrator supplies the bytes."""
    session_id = str(body.get("session_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", session_id):
        raise HelperError("Invalid session id")
    try:
        data = base64.b64decode(str(body.get("data") or ""), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise HelperError("Invalid base64 payload") from exc
    if not data:
        raise HelperError("Empty file")
    if len(data) > MAX_INBOX_BYTES:
        raise HelperError("File is too large", 413)

    folder = INBOX_ROOT / session_id
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uuid.uuid4().hex[:8]}-{_safe_inbox_name(str(body.get('name') or 'file'))}"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return {"path": str(target), "name": target.name, "size": len(data)}


def _git_sync(
    path: str, commit: str, remote: str = "", fetch_url: str = ""
) -> dict[str, Any]:
    """Align a target checkout to a commit without losing local work.

    Syncthing copies the working tree but not ``.git``, so the target often
    has the right files at an old HEAD.  This function fetches the commit,
    verifies that the working tree is *exactly* the commit tree using a
    temporary index, and only then resets HEAD/index/worktree.

    It refuses to touch a checkout with local commits or content that is not
    present in the requested commit.
    """
    if not path or not path.startswith("/"):
        raise HelperError("Path must be absolute")
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit or ""):
        raise HelperError("Invalid commit hash", 400)
    normalized = os.path.normpath(path)
    if not Path(normalized).exists():
        raise HelperError(f"Path does not exist: {normalized}", 404)

    def git(*args: str, timeout: int = 60, env: Optional[dict[str, str]] = None) -> str:
        return _run(["git", "-C", normalized, *args], timeout=timeout, extra_env=env)

    try:
        root = git("rev-parse", "--show-toplevel")
    except HelperError as exc:
        if not remote:
            raise HelperError(
                f"Not a git repository: {normalized}. Clone it or restore .git "
                "and retry.",
                400,
            ) from exc
        git("init")
        git("remote", "add", "origin", remote)
        root = normalized

    # A repository that exists but has no origin can still be initialised from
    # the source remote.
    try:
        git("remote", "get-url", "origin")
    except HelperError:
        if remote:
            git("remote", "add", "origin", remote)
        else:
            raise HelperError(
                "Repository has no origin remote; checkout the required commit "
                "manually or add origin and retry.",
                409,
            )

    origin_error: Optional[HelperError] = None
    try:
        git("fetch", "--prune", "origin", timeout=180)
    except HelperError as exc:
        origin_error = exc

    def has_commit() -> bool:
        try:
            git("cat-file", "-e", f"{commit}^{{commit}}")
            return True
        except HelperError:
            return False

    if not has_commit() and fetch_url:
        # Local-only repo or an unpushed commit: fetch directly from the
        # source checkout over SSH.  Fetch branches, not a bare SHA, so
        # servers with uploadpack.allowReachableSHA1InWant=false still work.
        try:
            git(
                "fetch",
                fetch_url,
                "+refs/heads/*:refs/herdr/source/*",
                timeout=240,
            )
        except HelperError as exc:
            raise HelperError(
                f"Cannot fetch commit {commit} from source: {exc}",
                502,
            ) from exc

    if not has_commit():
        if origin_error and not fetch_url:
            raise HelperError(f"Cannot fetch origin: {origin_error}", 502)
        raise HelperError(
            f"Commit {commit} is not available on origin or the source machine. "
            "Push it from the source or check SSH access and retry.",
            409,
        )

    local_commits = git("rev-list", "--count", f"{commit}..HEAD").strip()
    if local_commits and local_commits != "0":
        raise HelperError(
            f"Target has {local_commits} local commit(s) not present in "
            f"{commit}; reconcile them manually before transferring.",
            409,
        )

    commit_tree = git("rev-parse", f"{commit}^{{tree}}")
    fd, index_path = tempfile.mkstemp(prefix="herdr-git-index-")
    os.close(fd)
    try:
        env = {"GIT_INDEX_FILE": index_path}
        git("read-tree", commit, env=env)
        git("add", "-A", "--", ".", timeout=180, env=env)
        worktree_tree = git("write-tree", env=env)
        if worktree_tree != commit_tree:
            changed = git("diff-index", "--name-only", commit, env=env).splitlines()
            files = ", ".join(changed[:40])
            raise HelperError(
                "Target working tree has local changes not present in commit "
                f"{commit}: {files}. Commit or stash them first.",
                409,
            )
    finally:
        try:
            os.unlink(index_path)
        except OSError:
            pass

    git("reset", "--hard", commit)
    return {
        "status": "aligned",
        "path": normalized,
        "root": root,
        "head": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "commit": commit,
    }


def _git_status(path: str) -> dict[str, Any]:
    """Return branch/HEAD/dirty state for a working directory.

    Used by transfer and archive validation.  Read-only: never commits,
    checks out or pushes anything.
    """
    if not path or not path.startswith("/"):
        raise HelperError("Path must be absolute")
    normalized = os.path.normpath(path)
    if not Path(normalized).exists():
        raise HelperError(f"Path does not exist: {normalized}", 404)

    def git(*args: str) -> str:
        return _run(["git", "-C", normalized, *args], timeout=30)

    try:
        root = git("rev-parse", "--show-toplevel")
    except HelperError as exc:
        raise HelperError(f"Not a git repository: {normalized}", 400) from exc

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    head = git("rev-parse", "HEAD")
    changed = [
        line for line in git("status", "--porcelain=v1").splitlines() if line.strip()
    ]

    remote = ""
    try:
        remote = git("remote", "get-url", "origin")
    except HelperError:
        pass

    ahead = behind = None
    try:
        counts = git("rev-list", "--left-right", "--count", "@{u}...HEAD")
        behind_str, ahead_str = counts.split()
        behind, ahead = int(behind_str), int(ahead_str)
    except (HelperError, ValueError):
        pass

    return {
        "path": normalized,
        "root": root,
        "branch": branch,
        "head": head,
        "dirty": bool(changed),
        "changed_files": changed[:100],
        "remote": remote,
        "ahead": ahead,
        "behind": behind,
    }


def _agent_name(runtime_session_id: str) -> str:
    suffix = re.sub(r"[^a-z0-9]", "", runtime_session_id.lower())[-8:] or uuid.uuid4().hex[:8]
    return f"oc-{suffix}"


def _start_agent(pane_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Start (or resume) OpenCode in an existing restored pane."""
    runtime_id = str(body.get("runtime_session_id") or "")
    if not runtime_id:
        raise HelperError("runtime_session_id is required")
    cwd = _ensure_dir(str(body.get("cwd") or ""))
    pane = _pane_target(pane_id)
    current_agent = pane.get("agent")
    current_session = None
    try:
        info = _herdr_result(_run_json([HERDR, "agent", "get", pane_id]))
        agent_info = info.get("agent") or {}
        current_agent = agent_info.get("agent") or current_agent
        current_session = (agent_info.get("agent_session") or {}).get("value")
    except HelperError:
        pass

    if current_agent == "opencode" and current_session == runtime_id:
        return {
            "status": "already_running",
            "pane_id": pane_id,
            "runtime_session_id": runtime_id,
        }
    if current_agent:
        return {
            "status": "busy",
            "pane_id": pane_id,
            "agent": current_agent,
            "agent_session_id": current_session,
        }

    name = str(body.get("name") or _agent_name(runtime_id))
    started = _herdr_result(
        _run_json(
            [
                HERDR,
                "agent",
                "start",
                name,
                "--kind",
                "opencode",
                "--pane",
                pane_id,
                "--",
                "--session",
                runtime_id,
                cwd,
            ],
            timeout=60,
        )
    )
    return {
        "status": "started",
        "pane_id": pane_id,
        "agent_name": (started.get("agent") or {}).get("name") or name,
        "runtime_session_id": runtime_id,
        "cwd": cwd,
    }


def _open_pane(body: dict[str, Any]) -> dict[str, Any]:
    cwd = _ensure_dir(str(body.get("cwd") or ""))
    label = (str(body.get("label") or "herdr-opencode"))[:80]
    runtime_id = str(body.get("runtime_session_id") or "")
    if not runtime_id:
        raise HelperError("runtime_session_id is required")

    workspace = _herdr_result(
        _run_json(
            [
                HERDR,
                "workspace",
                "create",
                "--cwd",
                cwd,
                "--label",
                label,
                "--no-focus",
            ]
        )
    )
    pane = workspace.get("root_pane") or {}
    pane_id = pane.get("pane_id")
    workspace_id = (workspace.get("workspace") or {}).get("workspace_id")
    tab_id = (workspace.get("tab") or {}).get("tab_id")
    if not pane_id:
        raise HelperError("Herdr did not return a pane", 502)

    name = _agent_name(runtime_id)
    try:
        started = _herdr_result(
            _run_json(
                [
                    HERDR,
                    "agent",
                    "start",
                    name,
                    "--kind",
                    "opencode",
                    "--pane",
                    pane_id,
                    "--",
                    "--session",
                    runtime_id,
                    cwd,
                ],
                timeout=60,
            )
        )
    except HelperError:
        # Fallback for older Herdr versions: run the TUI directly in the pane.
        _run_json([HERDR, "pane", "run", pane_id, OPENCODE, "--session", runtime_id, cwd])
        started = {}

    return {
        "workspace_id": workspace_id,
        "tab_id": tab_id,
        "pane_id": pane_id,
        "agent_name": (started.get("agent") or {}).get("name") or name,
        "cwd": cwd,
        "runtime_session_id": runtime_id,
    }


def _close_pane(body: dict[str, Any], pane_id: str) -> dict[str, Any]:
    workspace_id = body.get("workspace_id")
    if workspace_id:
        _run_json([HERDR, "workspace", "close", str(workspace_id)])
    else:
        _run_json([HERDR, "pane", "close", pane_id])
    return {"closed": True, "pane_id": pane_id, "workspace_id": workspace_id}


def _pane_target(pane_id: str) -> dict[str, Any]:
    payload = _run_json([HERDR, "pane", "get", pane_id])
    return _herdr_result(payload).get("pane") or {}


def _send_pane(pane_id: str, body: dict[str, Any]) -> dict[str, Any]:
    text = str(body.get("text") or "")
    if not text:
        raise HelperError("text is required")
    pane = _pane_target(pane_id)
    if pane.get("agent"):
        _run_json([HERDR, "agent", "prompt", pane_id, text], timeout=120)
        return {"sent": True, "pane_id": pane_id, "mode": "agent"}
    _run_json([HERDR, "pane", "send-text", pane_id, text])
    _run_json([HERDR, "pane", "send-keys", pane_id, "enter"])
    return {"sent": True, "pane_id": pane_id, "mode": "terminal"}


def _read_pane(pane_id: str, lines: int) -> dict[str, Any]:
    pane = _pane_target(pane_id)
    if pane.get("agent"):
        raw = _run([HERDR, "agent", "read", pane_id, "--lines", str(lines), "--format", "text"])
    else:
        raw = _run([HERDR, "pane", "read", pane_id, "--lines", str(lines), "--format", "text"])
    return {"pane_id": pane_id, "output": raw}


def _json_body(
    handler: BaseHTTPRequestHandler, max_bytes: int = 1_000_000
) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or "0")
    if length <= 0:
        return {}
    if length > max_bytes:
        raise HelperError("Request body too large", 413)
    raw = handler.rfile.read(length)
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HelperError("Invalid JSON body", 400) from exc
    if not isinstance(body, dict):
        raise HelperError("JSON object expected", 400)
    return body


def _response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


class Handler(BaseHTTPRequestHandler):
    server_version = f"herdr-machine-helper/{VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(
            "%s - %s\n" % (self.address_string(), fmt % args)
        )

    def _authorized(self) -> bool:
        if not TOKEN:
            return False
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return False
        return hmac.compare_digest(header[7:], TOKEN)

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if not self._authorized():
            _response(self, 401, {"error": "unauthorized"})
            return
        try:
            if method == "GET" and path == "/health":
                _response(
                    self,
                    200,
                    {
                        "status": "ok",
                        "version": VERSION,
                        "hostname": socket.gethostname(),
                    },
                )
                return
            if method == "GET" and path == "/panes":
                _response(self, 200, _pane_payload())
                return
            if method == "POST" and path == "/panes/open":
                _response(self, 200, _open_pane(_json_body(self)))
                return
            if method == "POST" and path == "/fs/ensure-dir":
                body = _json_body(self)
                _response(self, 200, {"path": _ensure_dir(str(body.get("path") or ""))})
                return
            if method == "POST" and path == "/fs/inbox-write":
                _response(self, 200, _write_inbox(_json_body(self, 30_000_000)))
                return
            if method == "POST" and path == "/git/status":
                body = _json_body(self)
                _response(self, 200, _git_status(str(body.get("path") or "")))
                return
            if method == "POST" and path == "/git/sync":
                body = _json_body(self)
                _response(
                    self,
                    200,
                    _git_sync(
                        str(body.get("path") or ""),
                        str(body.get("commit") or ""),
                        str(body.get("remote") or ""),
                        str(body.get("fetch_url") or ""),
                    ),
                )
                return

            match = re.fullmatch(r"/panes/([^/]+)/(output|send|close|agent/start)", path)
            if match:
                pane_id = unquote(match.group(1))
                action = match.group(2)
                if method == "GET" and action == "output":
                    lines = int(parsed.query and dict(
                        part.split("=", 1) for part in parsed.query.split("&") if "=" in part
                    ).get("lines", "100") or 100)
                    _response(self, 200, _read_pane(pane_id, max(1, min(lines, 500))))
                    return
                if method == "POST" and action == "send":
                    _response(self, 200, _send_pane(pane_id, _json_body(self)))
                    return
                if method == "POST" and action == "close":
                    _response(self, 200, _close_pane(_json_body(self), pane_id))
                    return
                if method == "POST" and action == "agent/start":
                    _response(self, 200, _start_agent(pane_id, _json_body(self)))
                    return

            _response(self, 404, {"error": "not found"})
        except HelperError as exc:
            _response(self, exc.status, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            _response(self, 500, {"error": str(exc)})

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")


def main() -> None:
    if not TOKEN:
        raise SystemExit(
            "Set MACHINE_HELPER_TOKEN or create ~/.config/herdr-helper/token"
        )
    host = os.getenv("MACHINE_HELPER_BIND") or _detect_tailscale_ip()
    port = int(os.getenv("MACHINE_HELPER_PORT", "49375"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"machine helper listening on {host}:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
