"""Tests for starting OpenCode in an existing Herdr pane."""

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "machine_helper" / "app.py"
spec = importlib.util.spec_from_file_location("machine_helper_app_agent", MODULE_PATH)
helper = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(helper)


def test_start_agent_in_shell_pane(monkeypatch):
    calls = []

    def fake_run_json(args, timeout=60):
        calls.append(args)
        if args[1:3] == ["pane", "get"]:
            return {"result": {"pane": {"pane_id": "w1:p1", "agent": None}}}
        if args[1:3] == ["agent", "get"]:
            raise helper.HelperError("no agent")
        if args[1:3] == ["agent", "start"]:
            return {"result": {"agent": {"name": "oc-ses1"}}}
        raise AssertionError(args)

    monkeypatch.setattr(helper, "_run_json", fake_run_json)
    result = helper._start_agent(
        "w1:p1", {"runtime_session_id": "ses_1", "cwd": "/tmp"}
    )

    assert result["status"] == "started"
    start = [call for call in calls if call[1:3] == ["agent", "start"]][0]
    assert "--session" in start
    assert "ses_1" in start


def test_start_agent_already_running(monkeypatch):
    def fake_run_json(args, timeout=60):
        if args[1:3] == ["pane", "get"]:
            return {"result": {"pane": {"pane_id": "w1:p1", "agent": "opencode"}}}
        if args[1:3] == ["agent", "get"]:
            return {
                "result": {
                    "agent": {
                        "agent": "opencode",
                        "agent_session": {"value": "ses_1"},
                    }
                }
            }
        raise AssertionError(args)

    monkeypatch.setattr(helper, "_run_json", fake_run_json)
    result = helper._start_agent(
        "w1:p1", {"runtime_session_id": "ses_1", "cwd": "/tmp"}
    )
    assert result["status"] == "already_running"


def test_start_agent_busy_with_other_session(monkeypatch):
    def fake_run_json(args, timeout=60):
        if args[1:3] == ["pane", "get"]:
            return {"result": {"pane": {"pane_id": "w1:p1", "agent": "opencode"}}}
        if args[1:3] == ["agent", "get"]:
            return {
                "result": {
                    "agent": {
                        "agent": "opencode",
                        "agent_session": {"value": "ses_other"},
                    }
                }
            }
        raise AssertionError(args)

    monkeypatch.setattr(helper, "_run_json", fake_run_json)
    result = helper._start_agent(
        "w1:p1", {"runtime_session_id": "ses_1", "cwd": "/tmp"}
    )
    assert result["status"] == "busy"
    assert result["agent_session_id"] == "ses_other"


def test_pane_payload_includes_agent_session(monkeypatch):
    def fake_run_json(args, timeout=60):
        if args[1:3] == ["api", "snapshot"]:
            return {
                "result": {
                    "snapshot": {
                        "panes": [
                            {
                                "pane_id": "w1:p1",
                                "workspace_id": "w1",
                                "tab_id": "w1:t1",
                                "cwd": "/tmp",
                                "agent": "opencode",
                            }
                        ],
                        "focused_pane_id": "w1:p1",
                    }
                }
            }
        if args[1:3] == ["workspace", "list"]:
            return {"result": {"workspaces": [{"workspace_id": "w1", "label": "ws"}]}}
        if args[1:3] == ["agent", "list"]:
            return {
                "result": {
                    "agents": [
                        {
                            "pane_id": "w1:p1",
                            "agent_session": {"value": "ses_1"},
                        }
                    ]
                }
            }
        raise AssertionError(args)

    monkeypatch.setattr(helper, "_run_json", fake_run_json)
    payload = helper._pane_payload()
    assert payload["panes"][0]["agent_session_id"] == "ses_1"
