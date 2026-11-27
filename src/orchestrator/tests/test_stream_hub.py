"""Tests for OpenCode SSE fan-out."""

import asyncio

import pytest

from app.services.stream_hub import StreamHub


@pytest.mark.asyncio
async def test_text_deltas_and_done_are_fanned_out():
    hub = StreamHub()
    queue: asyncio.Queue = asyncio.Queue()
    hub._subscribers["ses_1"] = {queue}

    await hub._handle(
        "desktop",
        {
            "type": "session.execution.started",
            "data": {"sessionID": "ses_1"},
        },
    )
    await hub._handle(
        "desktop",
        {
            "type": "session.text.delta",
            "data": {
                "sessionID": "ses_1",
                "assistantMessageID": "msg_1",
                "ordinal": 0,
                "delta": "Hel",
            },
        },
    )
    await hub._handle(
        "desktop",
        {
            "type": "session.text.delta",
            "data": {
                "sessionID": "ses_1",
                "assistantMessageID": "msg_1",
                "ordinal": 0,
                "delta": "lo",
            },
        },
    )

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    delta = [event for event in events if event["type"] == "text.delta"][-1]
    assert delta["text"] == "Hello"

    await hub._handle(
        "desktop",
        {
            "type": "session.text.ended",
            "data": {
                "sessionID": "ses_1",
                "assistantMessageID": "msg_1",
                "ordinal": 0,
                "text": "Hello!",
            },
        },
    )
    await hub._handle(
        "desktop",
        {
            "type": "session.execution.succeeded",
            "data": {"sessionID": "ses_1"},
        },
    )

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    done = [event for event in events if event["type"] == "done"][-1]
    assert done["message_id"] == "msg_1"
    assert done["text"] == "Hello!"
    assert done["status"] == "succeeded"


@pytest.mark.asyncio
async def test_events_for_unknown_session_do_not_crash():
    hub = StreamHub()
    await hub._handle(
        "desktop",
        {"type": "session.text.delta", "data": {"delta": "ignored"}},
    )
    assert hub._state == {}


@pytest.mark.asyncio
async def test_tool_events_are_fanned_out():
    hub = StreamHub()
    queue: asyncio.Queue = asyncio.Queue()
    hub._subscribers["ses_1"] = {queue}

    await hub._handle(
        "desktop",
        {
            "type": "session.tool.input.started",
            "data": {
                "sessionID": "ses_1",
                "assistantMessageID": "msg_1",
                "id": "tool_1",
                "name": "bash",
            },
        },
    )
    await hub._handle(
        "desktop",
        {
            "type": "session.tool.success",
            "data": {
                "sessionID": "ses_1",
                "assistantMessageID": "msg_1",
                "id": "tool_1",
                "content": [],
                "executed": True,
            },
        },
    )

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    assert [event["state"] for event in events] == ["running", "success"]
    assert all(event["name"] == "bash" for event in events)


@pytest.mark.asyncio
async def test_subscribe_uses_runtime_session_id():
    hub = StreamHub()
    hub._ensure_task = lambda machine_id: None
    stream = hub.subscribe("desktop", "sess-logical", "ses-runtime")
    next_event = asyncio.create_task(stream.__anext__())
    await asyncio.sleep(0)

    assert "ses-runtime" in hub._subscribers
    queue = next(iter(hub._subscribers["ses-runtime"]))
    queue.put_nowait({"type": "text.delta", "text": "ok"})

    assert await next_event == {"type": "text.delta", "text": "ok"}
    await stream.aclose()
    assert "ses-runtime" not in hub._subscribers
