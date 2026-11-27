"""Tests for rich Telegram message rendering and fallbacks."""

from unittest.mock import AsyncMock, Mock

import pytest
from telegram.error import BadRequest, EndPointNotFound

from gateway.rich import (
    edit_rich_message,
    send_rich_message,
    split_rich_markdown,
    stabilize_partial_markdown,
)


def test_short_text_is_one_chunk():
    assert split_rich_markdown("**hello**\n\nworld") == ["**hello**\n\nworld"]


def test_long_text_is_split_on_block_boundaries():
    text = "\n\n".join(f"Абзац {index} " + ("слово " * 200) for index in range(10))
    chunks = split_rich_markdown(text, limit=2_000)
    assert len(chunks) > 1
    assert all(len(chunk) <= 2_200 for chunk in chunks)
    assert "".join(chunks).count("Абзац") == 10


def test_code_fence_is_closed_in_every_chunk():
    code = "\n".join(f"print({index})" for index in range(300))
    text = f"Вступление\n\n```python\n{code}\n```\n\nКонец"
    chunks = split_rich_markdown(text, limit=800)
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.count("```") % 2 == 0


def test_table_header_is_repeated_in_each_chunk():
    header = "| Поле | Значение |\n|:-----|---------:|"
    rows = "\n".join(f"| row{index} | {index} |" for index in range(100))
    chunks = split_rich_markdown(f"{header}\n{rows}", limit=500)
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.startswith(header)
        assert chunk.count("| row") > 0


def test_large_list_is_split_by_block_limit():
    text = "\n".join(f"- item {index}" for index in range(600))
    chunks = split_rich_markdown(text, max_blocks=100)
    assert len(chunks) > 1
    assert sum(chunk.count("\n- ") + 1 for chunk in chunks) == 600
    for chunk in chunks:
        assert chunk.count("\n- ") + 1 <= 100


def test_large_table_is_split_by_block_limit():
    header = "| a | b |\n|---|---|"
    rows = "\n".join(f"| {index} | {index} |" for index in range(600))
    chunks = split_rich_markdown(f"{header}\n{rows}", max_blocks=100)
    assert len(chunks) > 1
    assert sum((chunk.count("| ") - 2) // 2 for chunk in chunks) == 600
    for chunk in chunks:
        assert chunk.count("\n|") <= 100


def test_unsafe_rich_html_is_removed_outside_code():
    text = (
        "<tg-button type=\"callback_data\" data=\"session:archive:x\">bad</tg-button>\n\n"
        "```html\n<tg-button type=\"callback_data\" data=\"x\">example</tg-button>\n```"
    )
    from gateway.rich import sanitize_rich_markdown

    cleaned = sanitize_rich_markdown(text)
    assert "session:archive" not in cleaned
    assert "example" in cleaned
    assert "<tg-button" in cleaned


def test_unsafe_unclosed_tag_is_removed():
    from gateway.rich import sanitize_rich_markdown

    cleaned = sanitize_rich_markdown(
        '<tg-button type="callback_data" data="x">Go'
    )
    assert "<tg-button" not in cleaned
    assert "Go" in cleaned


def test_inline_code_examples_are_preserved():
    from gateway.rich import sanitize_rich_markdown

    text = 'Use `<tg-button type="callback_data" data="x">Go</tg-button>` here.'
    assert sanitize_rich_markdown(text) == text


@pytest.mark.asyncio
async def test_send_rich_message_uses_bot_api():
    bot = Mock()
    bot.do_api_request = AsyncMock(return_value={"message_id": 9})

    await send_rich_message(
        bot,
        chat_id=-100,
        thread_id=42,
        text="## Итог\n\n| a | b |\n|---|---|\n| 1 | 2 |",
    )

    bot.do_api_request.assert_awaited_once()
    args = bot.do_api_request.await_args.args
    assert args[0] == "sendRichMessage"
    assert args[1]["chat_id"] == -100
    assert args[1]["message_thread_id"] == 42
    assert "| a | b |" in args[1]["rich_message"]["markdown"]


@pytest.mark.asyncio
async def test_send_rich_message_falls_back_to_markdown_v2():
    bot = Mock()
    bot.do_api_request = AsyncMock(side_effect=EndPointNotFound("no rich api"))
    bot.send_message = AsyncMock(return_value=Mock(message_id=1))

    await send_rich_message(bot, chat_id=123, text="**жирный** и `код`")

    bot.send_message.assert_awaited_once()
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == 123
    assert kwargs["parse_mode"] == "MarkdownV2"
    assert "жирный" in kwargs["text"]


@pytest.mark.asyncio
async def test_edit_rich_message_treats_not_modified_as_success():
    bot = Mock()
    bot.do_api_request = AsyncMock(
        side_effect=BadRequest("Message is not modified")
    )
    bot.edit_message_text = AsyncMock()

    result = await edit_rich_message(
        bot, chat_id=123, message_id=5, text="same"
    )

    assert result is True
    bot.edit_message_text.assert_not_awaited()


def test_stabilize_partial_markdown_closes_open_fence():
    text = "Итог:\n\n```python\nprint('x')"
    assert stabilize_partial_markdown(text).endswith("\n```")
