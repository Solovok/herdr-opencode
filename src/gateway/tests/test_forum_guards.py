"""Regression tests: General must never render inside a session topic."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from telegram import Chat, Update, User
from telegram.ext import ApplicationHandlerStop

from gateway.forum.commands import handle_forum_command
from gateway.handlers.callbacks import handle_callback_query

FORUM_CHAT = -100


def make_config():
    return SimpleNamespace(
        telegram=SimpleNamespace(
            forum=SimpleNamespace(
                enabled=True,
                chat_id=FORUM_CHAT,
                general_thread_id=1,
            ),
            whitelist_user_ids=[123],
            whitelist_chat_ids=[FORUM_CHAT],
            rate_limit=SimpleNamespace(requests_per_minute=30, burst=10),
        )
    )


def make_command_update(text: str = "/start", thread_id: int = 10):
    update = Mock(spec=Update)
    update.effective_user = User(id=123, is_bot=False, first_name="Test")
    update.effective_chat = Chat(id=FORUM_CHAT, type="supergroup")
    update.effective_message = Mock()
    update.effective_message.text = text
    update.effective_message.message_thread_id = thread_id
    update.effective_message.reply_text = AsyncMock()
    return update


def make_callback_update(data: str = "menu:main", thread_id: int = 10):
    query = Mock()
    query.data = data
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.from_user = User(id=123, is_bot=False, first_name="Test")
    query.message = SimpleNamespace(chat_id=FORUM_CHAT, message_thread_id=thread_id)

    update = Mock(spec=Update)
    update.effective_user = query.from_user
    update.effective_chat = Chat(id=FORUM_CHAT, type="supergroup")
    update.callback_query = query
    return update, query


def make_record():
    return SimpleNamespace(state="active", session_id="sess-1")


@pytest.mark.asyncio
async def test_start_in_topic_shows_topic_help_not_general_menu():
    update = make_command_update("/start")
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=make_record())
    store.get_state = AsyncMock(return_value=None)
    with (
        patch("gateway.forum.commands.get_config", return_value=make_config()),
        patch("gateway.forum.commands.get_topic_store", return_value=store),
        patch("gateway.forum.commands.get_forum_service", return_value=Mock()),
        patch("gateway.forum.commands.get_orchestrator", return_value=Mock()),
    ):
        with pytest.raises(ApplicationHandlerStop):
            await handle_forum_command(update, Mock())

    text = update.effective_message.reply_text.await_args.args[0]
    assert "Сессия" in text
    assert "Обычный текст" in text
    assert "Herdr Control" not in text
    assert "Главное меню" not in text


@pytest.mark.asyncio
async def test_help_full_in_topic_describes_archive_semantics():
    update = make_command_update("/help full")
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=make_record())
    store.get_state = AsyncMock(return_value=None)
    with (
        patch("gateway.forum.commands.get_config", return_value=make_config()),
        patch("gateway.forum.commands.get_topic_store", return_value=store),
        patch("gateway.forum.commands.get_forum_service", return_value=Mock()),
        patch("gateway.forum.commands.get_orchestrator", return_value=Mock()),
    ):
        with pytest.raises(ApplicationHandlerStop):
            await handle_forum_command(update, Mock())

    text = update.effective_message.reply_text.await_args.args[0]
    assert "Кнопки закрепа" in text
    assert "тема остаётся" in text
    assert "история сохраняется" in text


@pytest.mark.asyncio
async def test_general_command_in_topic_is_refused():
    update = make_command_update("/new")
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=make_record())
    store.get_state = AsyncMock(return_value=None)
    with (
        patch("gateway.forum.commands.get_config", return_value=make_config()),
        patch("gateway.forum.commands.get_topic_store", return_value=store),
        patch("gateway.forum.commands.get_forum_service", return_value=Mock()),
    ):
        with pytest.raises(ApplicationHandlerStop):
            await handle_forum_command(update, Mock())

    text = update.effective_message.reply_text.await_args.args[0]
    assert "только в General" in text


@pytest.mark.asyncio
async def test_command_in_unbound_topic_offers_bind():
    update = make_command_update("/status")
    store = Mock()
    store.get_by_thread = AsyncMock(return_value=None)
    store.get_state = AsyncMock(return_value=None)
    with (
        patch("gateway.forum.commands.get_config", return_value=make_config()),
        patch("gateway.forum.commands.get_topic_store", return_value=store),
        patch("gateway.forum.commands.get_forum_service", return_value=Mock()),
    ):
        with pytest.raises(ApplicationHandlerStop):
            await handle_forum_command(update, Mock())

    text = update.effective_message.reply_text.await_args.args[0]
    assert "/bind" in text
    assert "Herdr Control" not in text


@pytest.mark.asyncio
async def test_general_menu_callback_is_blocked_in_topic():
    update, query = make_callback_update("menu:main")
    with (
        patch("gateway.handlers.callbacks.get_config", return_value=make_config()),
        patch("gateway.handlers.callbacks.authorized", return_value=True),
        patch("gateway.handlers.callbacks.rate_limited", return_value=False),
    ):
        await handle_callback_query(update, Mock())

    assert query.answer.await_args.kwargs["show_alert"] is True
    assert "General" in query.answer.await_args.kwargs["text"]
    query.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_general_menu_callback_still_works_in_general():
    update, query = make_callback_update("menu:main", thread_id=1)
    with (
        patch("gateway.handlers.callbacks.get_config", return_value=make_config()),
        patch("gateway.handlers.callbacks.authorized", return_value=True),
        patch("gateway.handlers.callbacks.rate_limited", return_value=False),
        patch("gateway.handlers.callbacks.get_orchestrator", return_value=Mock()),
        patch("gateway.handlers.callbacks.write_audit", new=AsyncMock()),
        patch(
            "gateway.handlers.callbacks.MenuBuilder.create_main_menu",
            return_value=Mock(),
        ),
    ):
        await handle_callback_query(update, Mock())

    query.edit_message_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_safe_answer_ignores_expired_callback():
    from telegram.error import BadRequest

    from gateway.handlers.common import safe_answer

    query = Mock()
    query.answer = AsyncMock(side_effect=BadRequest("Query is too old"))

    assert await safe_answer(query) is None
