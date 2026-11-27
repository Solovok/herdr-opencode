"""Deferred restore UX: structured target-unreachable errors and choices."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from gateway.client import OrchestratorAPIError
from gateway.config import Config, HistoryConfig
from gateway.handlers.callbacks import handle_session_action


def make_config():
    return SimpleNamespace(
        telegram=SimpleNamespace(
            forum=SimpleNamespace(
                enabled=False,
                chat_id=None,
                general_thread_id=None,
            ),
            whitelist_user_ids=[123],
        ),
        history=SimpleNamespace(auto_restore=True),
        ui=SimpleNamespace(timezone="UTC", language="ru"),
    )


def make_query():
    query = Mock()
    query.data = "session:transfer_confirm:sess-1:desktop"
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.from_user = SimpleNamespace(id=123, username="tester")
    query.message = SimpleNamespace(chat_id=123, message_thread_id=None)
    return query


def button_callbacks(reply_markup):
    keyboard = reply_markup.inline_keyboard
    return [button.callback_data for row in keyboard for button in row]


@pytest.mark.asyncio
async def test_transfer_to_offline_target_offers_archive_defer_cancel():
    orchestrator = Mock()
    orchestrator.transfer_session = AsyncMock(
        side_effect=OrchestratorAPIError(
            "Herdr helper on desktop is unreachable; the pane cannot be opened.",
            status_code=409,
            details={
                "code": "target_unreachable",
                "message": "Herdr helper on desktop is unreachable.",
                "target_machine_id": "desktop",
            },
        )
    )
    query = make_query()

    with (
        patch(
            "gateway.handlers.callbacks.get_orchestrator",
            return_value=orchestrator,
        ),
        patch("gateway.handlers.callbacks.get_config", return_value=make_config()),
    ):
        await handle_session_action(query, Mock(), ["transfer_confirm", "sess-1", "desktop"])

    text = query.edit_message_text.await_args.args[0]
    callbacks = button_callbacks(query.edit_message_text.await_args.kwargs["reply_markup"])

    assert "session:archive:sess-1" in callbacks
    assert "session:defer:sess-1:desktop" in callbacks
    assert "session:cancel_defer:sess-1" in callbacks
    assert "недоступен" in text


@pytest.mark.asyncio
async def test_archive_requires_confirmation():
    orchestrator = Mock()
    query = make_query()

    with patch(
        "gateway.handlers.callbacks.get_orchestrator",
        return_value=orchestrator,
    ):
        await handle_session_action(query, Mock(), ["archive", "sess-1"])

    text = query.edit_message_text.await_args.args[0]
    callbacks = button_callbacks(query.edit_message_text.await_args.kwargs["reply_markup"])
    assert "В архив" in text
    assert "session:archive_confirm:sess-1" in callbacks
    assert "session:archive_cancel:sess-1" in callbacks
    orchestrator.archive_session.assert_not_called()


@pytest.mark.asyncio
async def test_defer_saves_history_with_auto_restore_flag():
    orchestrator = Mock()
    orchestrator.defer_transfer = AsyncMock(
        return_value={
            "session": {"id": "sess-1"},
            "deferred_restore": {"id": "intent-1", "auto_restore": True},
            "snapshot_id": "snap-1",
        }
    )
    forum = Mock()
    forum.archive = AsyncMock()
    forum.chat_id = -100
    forum.bot = Mock()
    forum.bot.send_message = AsyncMock()
    query = make_query()

    with (
        patch(
            "gateway.handlers.callbacks.get_orchestrator",
            return_value=orchestrator,
        ),
        patch("gateway.handlers.callbacks.get_config", return_value=make_config()),
        patch("gateway.bot.get_forum_service", return_value=forum),
    ):
        await handle_session_action(query, Mock(), ["defer", "sess-1", "desktop"])

    orchestrator.defer_transfer.assert_awaited_once()
    args = orchestrator.defer_transfer.await_args.args
    kwargs = orchestrator.defer_transfer.await_args.kwargs
    assert args == ("sess-1", "desktop")
    assert kwargs["auto_restore"] is True
    assert kwargs["request_id"]
    forum.archive.assert_awaited_once_with("sess-1")
    forum.bot.send_message.assert_awaited_once()


def test_history_config_defaults_to_auto_restore():
    assert HistoryConfig().auto_restore is True


def test_config_accepts_history_section():
    config = Config(
        telegram={"bot_token": "x", "whitelist_user_ids": [1]},
        history={"auto_restore": False},
    )
    assert config.history.auto_restore is False
