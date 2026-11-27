"""Tests for Russian user-facing error formatting."""

from gateway.client import OrchestratorAPIError
from gateway.user_errors import format_user_error


def test_dirty_target_mentions_commit_and_retry():
    message = format_user_error(
        OrchestratorAPIError(
            "Target working tree on desktop is dirty; commit or stash changes first: M app.py"
        )
    )

    assert "desktop" in message
    assert "незакоммиченные" in message
    assert "git status" in message
    assert "повторите" in message.lower()


def test_unreachable_source_mentions_machine_and_vpn():
    message = format_user_error(
        OrchestratorAPIError(
            "Source machine worker is unreachable: the runtime did not answer."
        )
    )

    assert "worker" in message
    assert "недоступна" in message
    assert "Tailscale" in message


def test_safe_point_mentions_stop_command():
    message = format_user_error(
        OrchestratorAPIError("Session is not at a safe point: agent is still working")
    )

    assert "безопасной точке" in message
    assert "/stop" in message


def test_network_error_is_translated():
    message = format_user_error(
        OrchestratorAPIError("Network error after 3 attempts: All connection attempts failed")
    )

    assert "оркестратор" in message.lower()
    assert "Tailscale" in message


def test_unknown_error_is_generic_and_has_hint():
    message = format_user_error(RuntimeError("unexpected failure"))

    assert "Не удалось выполнить операцию" in message
    assert "Повторите действие" in message
    assert "unexpected failure" not in message
