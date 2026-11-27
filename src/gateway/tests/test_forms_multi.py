"""Tests for multi-field form delivery and accumulated answers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.db import Database
from gateway.forum.form_answers import record_answer
from gateway.notifications.sender import NotificationSender
from gateway.topics.store import TopicStore


def make_form():
    return {
        "id": "frm_1",
        "title": "Two questions",
        "fields": [
            {
                "key": "q1",
                "type": "string",
                "title": "Question 1",
                "required": True,
                "options": [{"value": "a1", "label": "A1"}],
            },
            {
                "key": "q2",
                "type": "string",
                "title": "Question 2",
                "required": True,
                "options": [{"value": "a2", "label": "A2"}],
            },
        ],
    }


async def make_store():
    db = Database(":memory:")
    await db.create_tables()
    return TopicStore(db), db


@pytest.mark.asyncio
async def test_multi_field_form_is_sent_as_separate_messages():
    store, db = await make_store()
    bot_app = Mock()
    bot_app.bot = Mock()
    bot_app.bot.send_message = AsyncMock(
        side_effect=[
            SimpleNamespace(message_id=10),
            SimpleNamespace(message_id=11),
        ]
    )
    sender = NotificationSender(bot_app, db, topic_store=store)

    await sender.send_form_request(
        chat_id=123,
        session=SimpleNamespace(id="sess-1"),
        form=make_form(),
        thread_id=10,
    )

    assert bot_app.bot.send_message.await_count == 2
    first = bot_app.bot.send_message.await_args_list[0].kwargs
    second = bot_app.bot.send_message.await_args_list[1].kwargs
    assert "1/2" in first["text"]
    assert "2/2" in second["text"]
    assert first["message_thread_id"] == 10
    assert second["message_thread_id"] == 10

    state = await store.get_state(123, 10)
    assert state.state == "form_answers"
    assert state.data["messages"] == {"0": 10, "1": 11}
    await db.close()


@pytest.mark.asyncio
async def test_multi_field_answers_are_submitted_together():
    store, db = await make_store()
    await store.set_state(
        -100,
        10,
        "form_answers",
        {
            "form_id": "frm_1",
            "keys": ["q1", "q2"],
            "required": ["q1", "q2"],
            "answers": {},
            "labels": {},
            "messages": {"0": 10, "1": 11},
            "pending_text": None,
        },
    )
    form = make_form()
    message = Mock()
    message.reply_text = AsyncMock()
    bot = Mock()
    bot.edit_message_text = AsyncMock()
    orchestrator = Mock()
    orchestrator.reply_form = AsyncMock()

    state = await store.get_state(-100, 10)
    await record_answer(
        store=store,
        bot=bot,
        message=message,
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        state=state,
        form=form,
        field_index=0,
        value="a1",
        label="A1",
        orchestrator=orchestrator,
    )
    orchestrator.reply_form.assert_not_awaited()

    state = await store.get_state(-100, 10)
    assert state.data["answers"] == {"q1": "a1"}
    await record_answer(
        store=store,
        bot=bot,
        message=message,
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        state=state,
        form=form,
        field_index=1,
        value="a2",
        label="A2",
        orchestrator=orchestrator,
    )

    orchestrator.reply_form.assert_awaited_once_with(
        "sess-1", "frm_1", {"q1": "a1", "q2": "a2"}
    )
    assert await store.get_state(-100, 10) is None
    assert bot.edit_message_text.await_count == 4
    assert "Форма отправлена" in message.reply_text.await_args.args[0]
    await db.close()
