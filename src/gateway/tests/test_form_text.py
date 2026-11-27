"""Tests for free-text answers to agent forms."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from gateway.db import Database
from gateway.forum.router import _handle_form_text, _text_answer
from gateway.topics.store import TopicStore


class TestTextAnswer:
    def test_string(self):
        assert _text_answer({"type": "string"}, "hello") == "hello"

    def test_multiselect(self):
        assert _text_answer({"type": "multiselect"}, "hello") == ["hello"]

    def test_integer(self):
        assert _text_answer({"type": "integer"}, "42") == 42

    def test_number(self):
        assert _text_answer({"type": "number"}, "3,5") == 3.5


async def make_store():
    db = Database(":memory:")
    await db.create_tables()
    return TopicStore(db), db


@pytest.mark.asyncio
async def test_custom_text_is_submitted_to_form():
    store, db = await make_store()
    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        title="session",
    )
    await store.set_state(
        -100, 10, "form_text", {"form_id": "frm_1", "field_index": 0}
    )
    state = await store.get_state(-100, 10)

    form = {
        "id": "frm_1",
        "fields": [
            {
                "key": "choice",
                "type": "string",
                "custom": True,
                "options": [{"value": "a", "label": "A"}],
            }
        ],
    }
    orchestrator = Mock()
    orchestrator.list_forms = AsyncMock(return_value=[form])
    orchestrator.reply_form = AsyncMock()

    message = Mock()
    message.chat_id = -100
    message.message_thread_id = 10
    message.reply_text = AsyncMock()

    record = SimpleNamespace(session_id="sess-1")
    with patch("gateway.forum.router.get_orchestrator", return_value=orchestrator):
        handled = await _handle_form_text(
            message, store, record, state, "my own answer"
        )

    assert handled is True
    orchestrator.reply_form.assert_awaited_once_with(
        "sess-1", "frm_1", {"choice": "my own answer"}
    )
    assert await store.get_state(-100, 10) is None
    text = message.reply_text.await_args.args[0]
    assert "Ответ отправлен" in text
    await db.close()


@pytest.mark.asyncio
async def test_closed_form_is_reported_and_state_cleared():
    store, db = await make_store()
    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        title="session",
    )
    await store.set_state(
        -100, 10, "form_text", {"form_id": "frm_1", "field_index": 0}
    )
    state = await store.get_state(-100, 10)

    orchestrator = Mock()
    orchestrator.list_forms = AsyncMock(return_value=[])
    orchestrator.reply_form = AsyncMock()

    message = Mock()
    message.chat_id = -100
    message.message_thread_id = 10
    message.reply_text = AsyncMock()

    record = SimpleNamespace(session_id="sess-1")
    with patch("gateway.forum.router.get_orchestrator", return_value=orchestrator):
        handled = await _handle_form_text(message, store, record, state, "answer")

    assert handled is True
    orchestrator.reply_form.assert_not_awaited()
    assert await store.get_state(-100, 10) is None
    assert "закрыта" in message.reply_text.await_args.args[0]
    await db.close()


@pytest.mark.asyncio
async def test_text_button_arms_topic_state():
    from gateway.handlers.callbacks import handle_form_callback

    store, db = await make_store()
    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        title="session",
    )
    form = {
        "id": "frm_1",
        "fields": [
            {
                "key": "choice",
                "type": "string",
                "custom": True,
                "options": [{"value": "a", "label": "A"}],
            }
        ],
    }
    orchestrator = Mock()
    orchestrator.list_forms = AsyncMock(return_value=[form])
    orchestrator.reply_form = AsyncMock()

    query = Mock()
    query.message = Mock()
    query.message.chat_id = -100
    query.message.message_thread_id = 10
    query.message.reply_text = AsyncMock()

    with (
        patch("gateway.handlers.callbacks.get_topic_store", return_value=store),
        patch(
            "gateway.handlers.callbacks.get_orchestrator",
            return_value=orchestrator,
        ),
    ):
        await handle_form_callback(query, Mock(), ["text", "frm_1", "0"])

    state = await store.get_state(-100, 10)
    assert state.state == "form_text"
    assert state.data["form_id"] == "frm_1"
    assert state.data["field_index"] == 0
    assert "Отправьте свой ответ" in query.message.reply_text.await_args.args[0]
    await db.close()
