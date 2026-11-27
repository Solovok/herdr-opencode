"""Tests for forum topic storage and transport."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.db import Database
from gateway.topics.service import ForumTopicService, build_panel
from gateway.topics.store import TopicStore


async def make_store():
    db = Database(":memory:")
    await db.create_tables()
    return TopicStore(db), db


@pytest.mark.asyncio
async def test_topic_binding_and_state_are_isolated():
    store, db = await make_store()
    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-a",
        title="A",
        project_id="p",
        machine_id="desktop",
    )
    await store.bind(
        chat_id=-100,
        thread_id=11,
        session_id="sess-b",
        title="B",
    )
    await store.set_state(-100, 10, "chat", {"x": 1})
    await store.set_state(-100, 11, "wizard", {"y": 2})

    a = await store.get_by_thread(-100, 10)
    b = await store.get_by_thread(-100, 11)
    assert a.session_id == "sess-a"
    assert b.session_id == "sess-b"
    assert (await store.get_state(-100, 10)).state == "chat"
    assert (await store.get_state(-100, 11)).state == "wizard"
    await db.close()


@pytest.mark.asyncio
async def test_forum_topic_create_send_rename_archive():
    store, db = await make_store()
    bot = Mock()
    bot.create_forum_topic = AsyncMock(
        return_value=SimpleNamespace(message_thread_id=42)
    )
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=100))
    bot.pin_chat_message = AsyncMock()
    bot.edit_forum_topic = AsyncMock()
    bot.delete_forum_topic = AsyncMock()
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=True)

    record = await service.create(
        session_id="sess-a",
        title="project / machine / abc",
        project_id="project",
        machine_id="machine",
        pane_id="w1:p1",
    )
    assert record.thread_id == 42
    bot.pin_chat_message.assert_awaited_once()

    await service.send("sess-a", "hello")
    assert bot.send_message.await_args.kwargs["message_thread_id"] == 42

    await service.rename("sess-a", "short name")
    assert bot.edit_forum_topic.await_args.kwargs["name"] == "short name"

    await service.archive("sess-a")
    bot.delete_forum_topic.assert_awaited_once()
    assert (await store.get_by_session("sess-a")).state == "closed"
    await db.close()


@pytest.mark.asyncio
async def test_forum_send_rich_uses_topic_thread():
    store, db = await make_store()
    bot = Mock()
    bot.do_api_request = AsyncMock(return_value={"message_id": 100})
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=False)

    await store.bind(
        chat_id=-100,
        thread_id=42,
        session_id="sess-a",
        title="A",
    )

    await service.send_rich("sess-a", "## Итог\n\nГотово.")

    bot.do_api_request.assert_awaited_once()
    args = bot.do_api_request.await_args.args
    assert args[0] == "sendRichMessage"
    assert args[1]["chat_id"] == -100
    assert args[1]["message_thread_id"] == 42
    assert args[1]["rich_message"]["markdown"] == "## Итог\n\nГотово."
    await db.close()


def test_panel_uses_clear_archive_label():
    labels = [
        button.text
        for row in build_panel("sess-a").inline_keyboard
        for button in row
    ]
    assert "🗄 В архив" in labels
    assert "🗑 Удалить" not in labels
    assert "❓ Что делают кнопки" in labels


@pytest.mark.asyncio
async def test_archive_is_idempotent_for_closed_topic():
    store, db = await make_store()
    bot = Mock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=100))
    bot.pin_chat_message = AsyncMock()
    bot.delete_forum_topic = AsyncMock()
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=False)

    await store.bind(
        chat_id=-100,
        thread_id=42,
        session_id="sess-a",
        title="A",
    )
    await service.archive("sess-a")
    bot.delete_forum_topic.assert_awaited_once()

    await service.archive("sess-a")
    bot.delete_forum_topic.assert_awaited_once()
    await db.close()


@pytest.mark.asyncio
async def test_rebind_follows_pane_and_suppresses_old_session():
    store, db = await make_store()
    bot = Mock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=100))
    bot.edit_forum_topic = AsyncMock()
    bot.close_forum_topic = AsyncMock()
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=False)

    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-abc123",
        title="project / laptop / abc123",
        project_id="project",
        machine_id="laptop",
        pane_id="w1:p1",
    )
    record = await service.rebind(
        old_session_id="sess-abc123",
        new_session_id="sess-def456",
        project_id="project",
        machine_id="laptop",
        pane_id="w1:p1",
        session_title="Important dialog",
    )

    assert record.thread_id == 10
    assert record.session_id == "sess-def456"
    assert record.title.endswith("def456")
    assert await store.get_by_session("sess-abc123") is None
    assert await store.is_suppressed("sess-abc123") is True
    bot.edit_forum_topic.assert_awaited_once()
    text = bot.send_message.await_args.kwargs["text"]
    assert "Сессия в pane изменилась" in text
    await db.close()


@pytest.mark.asyncio
async def test_rebind_redirects_instead_of_closing_duplicate_topic():
    store, db = await make_store()
    bot = Mock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=100))
    bot.edit_forum_topic = AsyncMock()
    bot.close_forum_topic = AsyncMock()
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=False)

    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-old",
        title="project / laptop / old123",
    )
    await store.bind(
        chat_id=-100,
        thread_id=11,
        session_id="sess-new",
        title="project / laptop / new123",
    )

    record = await service.rebind(
        old_session_id="sess-old",
        new_session_id="sess-new",
        project_id="project",
        machine_id="laptop",
        pane_id="w1:p1",
    )

    assert record is None
    assert (await store.get_by_thread(-100, 10)).session_id == "sess-old"
    assert (await store.get_by_thread(-100, 11)).session_id == "sess-new"
    bot.close_forum_topic.assert_not_awaited()
    text = bot.send_message.await_args.kwargs["text"]
    assert "уже открыта в другой теме" in text
    await db.close()


@pytest.mark.asyncio
async def test_delivery_check_then_working_status_is_ephemeral():
    store, db = await make_store()
    bot = Mock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=100))
    bot.edit_message_text = AsyncMock()
    bot.delete_message = AsyncMock()
    service = ForumTopicService(bot, store, chat_id=-100, pin_panel=False)
    await store.bind(
        chat_id=-100,
        thread_id=10,
        session_id="sess-1",
        title="session",
    )

    await service.mark_delivered("sess-1", -100, 10)
    status = await store.get_status_by_session("sess-1")
    assert status.message_id == 100
    assert bot.send_message.await_args.kwargs["text"] == "✅ Принято\\!"

    await service.mark_working("sess-1")
    assert bot.edit_message_text.await_args.kwargs["text"] == "✅ Принято!\n⏳ Работаю ..."

    await service.mark_delivered("sess-1", -100, 10)
    assert bot.send_message.await_count == 1
    assert bot.edit_message_text.await_args.kwargs["text"] == "✅ Принято!"

    await service.mark_working("sess-1")
    await service.finish_working("sess-1")
    bot.delete_message.assert_awaited_once_with(chat_id=-100, message_id=100)
    assert await store.get_status_by_session("sess-1") is None
    await db.close()


@pytest.mark.asyncio
async def test_reopen_brings_archived_topic_back():
    store, db = await make_store()
    await store.bind(
        chat_id=-100, thread_id=10, session_id="sess-a", title="A"
    )
    await store.mark_closed("sess-a")

    record = await store.reopen("sess-a")

    assert record is not None
    assert record.state == "active"
    assert record.closed_at is None
    assert await store.reopen("missing") is None
    await db.close()


@pytest.mark.asyncio
async def test_answer_link_points_at_topic_message():
    store, db = await make_store()
    bot = Mock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=500))
    service = ForumTopicService(
        bot, store, chat_id=-1000000000001, pin_panel=False
    )
    await store.bind(
        chat_id=-1000000000001,
        thread_id=1384,
        session_id="sess-a",
        title="A",
    )

    await service.send_answer_link("sess-a", 2022)

    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == -1000000000001
    assert kwargs["message_thread_id"] == 1384
    assert kwargs["parse_mode"] == "HTML"
    assert "https://t.me/c/0000000001/1384/2022" in kwargs["text"]
    assert "смотреть ответ" in kwargs["text"]
    await db.close()
