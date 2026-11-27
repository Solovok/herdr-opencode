"""Tests for Telegram live streaming state."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import pytest

from gateway.config import StreamingConfig
from gateway.streaming import StreamManager, StreamState


@pytest.mark.asyncio
async def test_stream_manager_sends_initial_and_final_message():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(
        session_id="sess-1",
        chat_id=-100,
        thread_id=42,
    )
    manager._states["sess-1"] = state

    send = AsyncMock(return_value=[{"message_id": 10}])
    edit = AsyncMock(return_value={"message_id": 10})
    with (
        patch("gateway.streaming.send_rich_message", send),
        patch("gateway.streaming.edit_rich_message", edit),
    ):
        await manager._handle(
            "sess-1",
            {
                "type": "text.delta",
                "message_id": "msg-1",
                "text": "Hel",
            },
        )
        await asyncio.sleep(0.05)
        assert state.message_id == 10
        assert send.await_args.kwargs["text"] == "Hel"

        await manager._handle(
            "sess-1",
            {
                "type": "text.delta",
                "message_id": "msg-1",
                "text": "Hello",
            },
        )
        await asyncio.sleep(0.05)

        await manager._handle(
            "sess-1",
            {
                "type": "done",
                "message_id": "msg-1",
                "text": "Hello!",
                "status": "succeeded",
            },
        )

    assert manager.was_delivered("sess-1", "msg-1")
    info = manager.delivery_info("sess-1", "msg-1")
    assert info is not None
    assert info.message_id == 10
    assert info.age_seconds >= 0
    assert not manager.is_active("sess-1")
    assert state.message_id is None
    assert edit.await_args.kwargs["text"] == "Hello!"
    await manager.stop()


@pytest.mark.asyncio
async def test_private_chat_uses_rich_draft_then_final_message():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(
        session_id="sess-1",
        chat_id=123,
        thread_id=None,
        private=True,
        runtime_message_id="msg-1",
        draft_id=7,
    )
    manager._states["sess-1"] = state
    bot = manager.bot
    bot.do_api_request = AsyncMock(return_value=True)
    send = AsyncMock(return_value=[{"message_id": 20}])

    with patch("gateway.streaming.send_rich_message", send):
        await manager._handle(
            "sess-1",
            {"type": "text.delta", "message_id": "msg-1", "text": "Hi"},
        )
        await asyncio.sleep(0.05)

        draft_call = bot.do_api_request.await_args
        assert draft_call.args[0] == "sendRichMessageDraft"
        assert draft_call.args[1]["chat_id"] == 123
        assert draft_call.args[1]["draft_id"] == 7
        assert draft_call.args[1]["rich_message"]["markdown"] == "Hi"

        await manager._handle(
            "sess-1",
            {
                "type": "done",
                "message_id": "msg-1",
                "text": "Hi!",
                "status": "succeeded",
            },
        )

    send.assert_awaited_once()
    assert send.await_args.kwargs["chat_id"] == 123
    assert send.await_args.kwargs["text"] == "Hi!"
    assert manager.was_delivered("sess-1", "msg-1")
    await manager.stop()


@pytest.mark.asyncio
async def test_tool_status_is_shown_before_answer():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(session_id="sess-1", chat_id=-100, thread_id=42)
    manager._states["sess-1"] = state
    send = AsyncMock(return_value=[{"message_id": 10}])
    edit = AsyncMock(return_value={"message_id": 10})

    with (
        patch("gateway.streaming.send_rich_message", send),
        patch("gateway.streaming.edit_rich_message", edit),
    ):
        await manager._handle(
            "sess-1",
            {"type": "tool", "name": "bash", "state": "running"},
        )
        await asyncio.sleep(0.05)
        assert "🔧 bash" in send.await_args.kwargs["text"]

        await manager._handle(
            "sess-1",
            {"type": "text.delta", "message_id": "msg-1", "text": "answer"},
        )
        await asyncio.sleep(0.3)

    assert edit.await_args.kwargs["text"] == "answer"
    await manager.stop()


@pytest.mark.asyncio
async def test_final_waits_for_inflight_initial_send():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(session_id="sess-1", chat_id=-100, thread_id=42)
    manager._states["sess-1"] = state

    send_started = asyncio.Event()
    release = asyncio.Event()

    async def slow_send(*args, **kwargs):
        send_started.set()
        await release.wait()
        return [{"message_id": 10}]

    send = AsyncMock(side_effect=slow_send)
    edit = AsyncMock(return_value={"message_id": 10})
    with (
        patch("gateway.streaming.send_rich_message", send),
        patch("gateway.streaming.edit_rich_message", edit),
    ):
        await manager._handle(
            "sess-1",
            {"type": "text.delta", "message_id": "msg-1", "text": "Hi"},
        )
        await send_started.wait()
        final = asyncio.create_task(
            manager._handle(
                "sess-1",
                {
                    "type": "done",
                    "message_id": "msg-1",
                    "text": "Hi!",
                    "status": "succeeded",
                },
            )
        )
        await asyncio.sleep(0.05)
        assert not final.done()
        release.set()
        await final

    assert send.await_count == 1
    assert edit.await_args.kwargs["text"] == "Hi!"
    assert manager.was_delivered("sess-1", "msg-1")
    await manager.stop()


@pytest.mark.asyncio
async def test_stream_manager_does_not_send_final_without_partial():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(session_id="sess-1", chat_id=-100, thread_id=42)
    manager._states["sess-1"] = state
    send = AsyncMock(return_value=[{"message_id": 10}])

    with patch("gateway.streaming.send_rich_message", send):
        await manager._handle(
            "sess-1",
            {
                "type": "done",
                "message_id": "msg-1",
                "text": "late answer",
                "status": "succeeded",
            },
        )

    send.assert_not_awaited()
    assert not manager.was_delivered("sess-1", "msg-1")
    await manager.stop()


@pytest.mark.asyncio
async def test_stream_manager_falls_back_when_initial_send_fails():
    manager = StreamManager(
        orchestrator=Mock(),
        bot=Mock(),
        topic_store=Mock(),
        config=StreamingConfig(edit_interval_seconds=0),
    )
    state = StreamState(session_id="sess-1", chat_id=-100, thread_id=42)
    manager._states["sess-1"] = state

    with patch(
        "gateway.streaming.send_rich_message",
        AsyncMock(side_effect=RuntimeError("telegram down")),
    ):
        await manager._handle(
            "sess-1",
            {"type": "text.delta", "message_id": "msg-1", "text": "Hi"},
        )
        await asyncio.sleep(0.05)

    assert state.aborted
    assert not manager.was_delivered("sess-1", "msg-1")
    await manager.stop()
