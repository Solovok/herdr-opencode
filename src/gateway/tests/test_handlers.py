"""Tests for command helpers and validation."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from telegram import Chat, Message, Update, User

from gateway.handlers.commands import _build_form_answer, _session_actions
from gateway.handlers.common import authorized
from gateway.client.models import SessionResponse, SessionStatus
from gateway.utils.rate_limit import RateLimiter


def make_update(user_id=12345, chat_id=12345):
    update = Mock(spec=Update)
    update.effective_user = User(id=user_id, is_bot=False, first_name="Test")
    update.effective_chat = Chat(id=chat_id, type="private")
    update.message = Mock(spec=Message)
    update.message.reply_text = AsyncMock()
    return update


def make_config(user_ids=(12345,), chat_ids=()):
    return SimpleNamespace(
        telegram=SimpleNamespace(
            whitelist_user_ids=list(user_ids),
            whitelist_chat_ids=list(chat_ids),
            rate_limit=SimpleNamespace(requests_per_minute=30, burst=10),
        )
    )


class TestAuthorization:
    def test_authorized_user(self):
        with patch("gateway.bot.get_config", return_value=make_config()):
            assert authorized(make_update()) is True

    def test_unauthorized_user(self):
        with patch("gateway.bot.get_config", return_value=make_config(user_ids=(1,))):
            assert authorized(make_update(user_id=999)) is False

    def test_chat_whitelist(self):
        config = make_config(chat_ids=(777,))
        with patch("gateway.bot.get_config", return_value=config):
            assert authorized(make_update(chat_id=12345)) is False
            assert authorized(make_update(chat_id=777)) is True


class TestRateLimiter:
    def test_burst_then_reject(self):
        limiter = RateLimiter(requests_per_minute=60, burst=2)
        assert limiter.allow(1) is True
        assert limiter.allow(1) is True
        assert limiter.allow(1) is False
        assert limiter.allow(2) is True


class TestFormAnswer:
    def test_single_field_uses_text(self):
        form = {"fields": [{"id": "answer", "type": "string"}]}
        assert _build_form_answer(form, "hello") == {"answer": "hello"}

    def test_json_answer(self):
        form = {"fields": [{"id": "a"}, {"id": "b"}]}
        assert _build_form_answer(form, '{"a": 1, "b": true}') == {"a": 1, "b": True}

    def test_multiple_fields_require_json(self):
        form = {"fields": [{"id": "a"}, {"id": "b"}]}
        with pytest.raises(ValueError):
            _build_form_answer(form, "plain text")

    def test_no_fields(self):
        assert _build_form_answer({}, "hello") == {"value": "hello"}


class TestSessionActions:
    def test_running_has_pause_and_stop(self):
        session = SessionResponse(
            id="sess-1",
            project_id="proj",
            status=SessionStatus.RUNNING,
            owner_machine_id="laptop",
            lease_epoch=1,
            created_at="2026-10-26T00:00:00+00:00",
        )
        callbacks = [
            button.callback_data
            for row in _session_actions(session).inline_keyboard
            for button in row
        ]
        assert "session:pause:sess-1" in callbacks
        assert "session:stop:sess-1" in callbacks

    def test_paused_has_resume(self):
        session = SessionResponse(
            id="sess-1",
            project_id="proj",
            status=SessionStatus.PAUSED,
            owner_machine_id="laptop",
            lease_epoch=1,
            created_at="2026-10-26T00:00:00+00:00",
        )
        callbacks = [
            button.callback_data
            for row in _session_actions(session).inline_keyboard
            for button in row
        ]
        assert "session:resume:sess-1" in callbacks


@pytest.mark.asyncio
class TestCommandValidation:
    async def test_send_requires_two_args(self):
        from gateway.handlers.commands import send_command

        update = make_update()
        context = Mock(args=["sess-1"])
        with patch("gateway.bot.get_config", return_value=make_config()):
            await send_command(update, context)
        text = update.message.reply_text.await_args.args[0]
        assert "Использование" in text

    async def test_show_requires_session(self):
        from gateway.handlers.commands import show_command

        update = make_update()
        context = Mock(args=[])
        with patch("gateway.bot.get_config", return_value=make_config()):
            await show_command(update, context)
        text = update.message.reply_text.await_args.args[0]
        assert "Использование" in text

    async def test_start_command_shows_menu(self):
        from gateway.handlers.system import start_command

        update = make_update()
        context = Mock()
        with patch("gateway.bot.get_config", return_value=make_config()):
            await start_command(update, context)
        kwargs = update.message.reply_text.await_args.kwargs
        assert "Herdr Control" in update.message.reply_text.await_args.args[0]
        assert kwargs["reply_markup"] is not None

    async def test_start_command_denies_unknown_user(self):
        from gateway.handlers.system import start_command

        update = make_update(user_id=999)
        context = Mock()
        with patch("gateway.bot.get_config", return_value=make_config(user_ids=(1,))):
            await start_command(update, context)
        text = update.message.reply_text.await_args.args[0]
        assert "нет доступа" in text.lower()


@pytest.mark.asyncio
class TestSafeText:
    async def test_safe_edit_falls_back_to_plain_text(self):
        from telegram.error import BadRequest
        from gateway.handlers.common import safe_edit_text

        query = Mock()
        query.edit_message_text = AsyncMock(
            side_effect=[BadRequest("Can't parse entities: bad markdown"), None]
        )
        await safe_edit_text(query, "broken *markdown", parse_mode="Markdown")
        assert query.edit_message_text.await_count == 2
        second = query.edit_message_text.await_args.kwargs
        assert "parse_mode" not in second

    async def test_safe_reply_falls_back_to_plain_text(self):
        from telegram.error import BadRequest
        from gateway.handlers.common import safe_reply_text

        message = Mock()
        message.reply_text = AsyncMock(
            side_effect=[BadRequest("Can't find end of the entity"), None]
        )
        await safe_reply_text(message, "broken *markdown", parse_mode="Markdown")
        assert message.reply_text.await_count == 2
        assert "parse_mode" not in message.reply_text.await_args.kwargs

    async def test_safe_edit_ignores_not_modified(self):
        from telegram.error import BadRequest
        from gateway.handlers.common import safe_edit_text

        query = Mock()
        query.edit_message_text = AsyncMock(
            side_effect=BadRequest("Message is not modified: same content")
        )
        assert await safe_edit_text(query, "text", parse_mode="Markdown") is None
        assert query.edit_message_text.await_count == 1

    async def test_safe_edit_reraises_other_errors(self):
        from telegram.error import BadRequest
        from gateway.handlers.common import safe_edit_text

        query = Mock()
        query.edit_message_text = AsyncMock(
            side_effect=BadRequest("chat not found")
        )
        with pytest.raises(BadRequest):
            await safe_edit_text(query, "text", parse_mode="Markdown")


class TestMarkdownV2:
    def test_escapes_literal_punctuation_and_keeps_code(self):
        from gateway.markdown import render_v2

        rendered = render_v2(
            "*Test* — SATA-кабель, 40 GiB (ok). Всё работает! `sess-remote-1`"
        )
        assert rendered.startswith("*Test*")
        assert "SATA\\-кабель" in rendered
        assert "\\(ok\\)" in rendered
        assert "работает\\!" in rendered
        assert "`sess-remote-1`" in rendered

    def test_double_bold_becomes_single_bold(self):
        from gateway.markdown import render_v2

        assert render_v2("**Настройки**") == "*Настройки*"

    def test_plain_fallback_strips_markers(self):
        from gateway.markdown import render_v2, to_plain

        plain = to_plain(render_v2("*bold* and `code`"))
        assert plain == "bold and code"

    async def test_safe_edit_uses_markdown_v2_first(self):
        from gateway.handlers.common import safe_edit_text

        query = Mock()
        query.edit_message_text = AsyncMock()
        await safe_edit_text(query, "*bold* (text).", parse_mode="Markdown")
        args = query.edit_message_text.await_args.args
        kwargs = query.edit_message_text.await_args.kwargs
        assert kwargs["parse_mode"] == "MarkdownV2"
        assert args[0] == "*bold* \\(text\\)\\."


@pytest.mark.asyncio
async def test_help_command_denies_unknown_user():
    from gateway.handlers.system import help_command

    update = make_update(user_id=999)
    context = Mock()
    with patch("gateway.bot.get_config", return_value=make_config(user_ids=(1,))):
        await help_command(update, context)
    text = update.message.reply_text.await_args.args[0]
    assert "нет доступа" in text.lower()


@pytest.mark.asyncio
async def test_help_full_describes_archive_and_completion():
    from gateway.handlers.system import help_command

    update = make_update()
    context = Mock()
    context.args = ["full"]
    with patch("gateway.bot.get_config", return_value=make_config()):
        await help_command(update, context)

    text = update.message.reply_text.await_args.args[0]
    assert "В архив" in text
    assert "Завершить" in text
    assert "тема удаляется" in text
    assert "/approve" in text


@pytest.mark.asyncio
async def test_help_short_points_to_full_help():
    from gateway.handlers.system import help_command

    update = make_update()
    context = Mock()
    context.args = []
    with patch("gateway.bot.get_config", return_value=make_config()):
        await help_command(update, context)

    text = update.message.reply_text.await_args.args[0]
    assert "/help full" in text
    assert "/projects" not in text
    assert "/history" not in text
