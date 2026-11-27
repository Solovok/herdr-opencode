"""Tests for owner files in session topics."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.db import Database
from gateway.forum import files as files_module
from gateway.notifications.poller import EventPoller
from gateway.topics.store import TopicStore


def _config():
    return SimpleNamespace(
        telegram=SimpleNamespace(
            forum=SimpleNamespace(enabled=True, chat_id=-100, general_thread_id=1),
            whitelist_chat_ids=[],
        ),
        notifications=SimpleNamespace(throttle_seconds=300),
        event_polling=SimpleNamespace(
            enabled=True, interval_seconds=1, batch_size=50, max_cursor_age_hours=24
        ),
        streaming=SimpleNamespace(
            delivery_wait_seconds=3.0, final_notice_seconds=120.0
        ),
    )


def _record(session_id="sess-1", state="active"):
    return SimpleNamespace(
        session_id=session_id,
        state=state,
        chat_id=-100,
        thread_id=55,
    )


def _document_message(size=1234, name="ТЗ.xlsx"):
    download = AsyncMock(return_value=bytearray(b"data"))
    telegram_file = SimpleNamespace(download_as_bytearray=download)
    document = SimpleNamespace(
        file_name=name,
        file_size=size,
        file_unique_id="u1",
        get_file=AsyncMock(return_value=telegram_file),
    )
    return SimpleNamespace(
        document=document,
        photo=None,
        caption="положи в doc/",
        message_thread_id=55,
        chat=SimpleNamespace(id=-100),
    )


@pytest.mark.asyncio
async def test_forum_file_uploads_and_prompts(monkeypatch):
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=_record())
    orchestrator = Mock()
    orchestrator.upload_session_file = AsyncMock(
        return_value={"path": "/tmp/inbox/sess-1/ТЗ.xlsx", "name": "ТЗ.xlsx", "size": 4}
    )
    send_prompt = AsyncMock(return_value=True)

    monkeypatch.setattr(files_module, "get_config", lambda: _config())
    monkeypatch.setattr(files_module, "get_topic_store", lambda: store)
    monkeypatch.setattr(files_module, "get_orchestrator", lambda: orchestrator)
    monkeypatch.setattr(files_module, "send_prompt", send_prompt)

    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=-100),
        effective_message=_document_message(),
    )

    handled = await files_module.handle_forum_file(update, None)

    assert handled is True
    orchestrator.upload_session_file.assert_awaited_once_with(
        "sess-1", "ТЗ.xlsx", b"data"
    )
    text = send_prompt.await_args.kwargs["text"]
    assert "положи в doc/" in text
    assert "/tmp/inbox/sess-1/ТЗ.xlsx" in text
    assert "перемести" in text


@pytest.mark.asyncio
async def test_forum_file_rejects_oversized_document(monkeypatch):
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=_record())
    reply = AsyncMock()
    upload = AsyncMock()

    monkeypatch.setattr(files_module, "get_config", lambda: _config())
    monkeypatch.setattr(files_module, "get_topic_store", lambda: store)
    monkeypatch.setattr(
        files_module,
        "get_orchestrator",
        lambda: SimpleNamespace(upload_session_file=upload),
    )
    monkeypatch.setattr(files_module, "safe_reply_text", reply)

    message = _document_message(size=21 * 1024 * 1024)
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=-100),
        effective_message=message,
    )

    handled = await files_module.handle_forum_file(update, None)

    assert handled is True
    upload.assert_not_awaited()
    assert "20 МБ" in reply.await_args.args[1]


@pytest.mark.asyncio
async def test_file_ready_event_sends_document():
    db = Database(":memory:")
    await db.create_tables()
    store = TopicStore(db)
    await store.bind(
        chat_id=-100, thread_id=55, session_id="sess-1", title="topic"
    )

    bot_app = Mock()
    bot_app.bot = AsyncMock()
    orchestrator = Mock()
    orchestrator.download_file = AsyncMock(return_value=b"%PDF-1.4")
    poller = EventPoller(
        orchestrator=orchestrator,
        bot_app=bot_app,
        db=db,
        config=_config(),
        topic_store=store,
    )

    await poller._process_event(
        {
            "event_id": "evt-file",
            "logical_session_id": "sess-1",
            "event_type": "session.file_ready",
            "payload": {
                "session_id": "sess-1",
                "token": "t" * 32,
                "name": "report.pdf",
                "size": 8,
                "caption": "готово",
            },
        }
    )

    orchestrator.download_file.assert_awaited_once_with("t" * 32)
    bot_app.bot.send_document.assert_awaited_once()
    kwargs = bot_app.bot.send_document.await_args.kwargs
    assert kwargs["chat_id"] == -100
    assert kwargs["message_thread_id"] == 55
    assert kwargs["filename"] == "report.pdf"
    assert kwargs["caption"] == "готово"
    assert kwargs["document"].read() == b"%PDF-1.4"
    await db.close()
