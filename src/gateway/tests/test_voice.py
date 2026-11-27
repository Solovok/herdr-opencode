"""Tests for speech-to-text client and forum voice routing."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from gateway.client import SttClient, SttError


def make_config():
    return SimpleNamespace(
        telegram=SimpleNamespace(
            forum=SimpleNamespace(
                enabled=True,
                chat_id=-100,
                general_thread_id=1,
            )
        ),
        stt=SimpleNamespace(
            enabled=True,
            service_url="http://stt:9000",
            resolved_service_url="http://stt:9000",
            language="ru",
            transcriber="faster_whisper",
            timeout=60,
            max_file_mb=20,
        ),
    )


@pytest.mark.asyncio
async def test_stt_client_posts_audio_and_returns_text():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/transcribe"
        assert request.url.params["language"] == "ru"
        assert request.url.params["transcriber"] == "faster_whisper"
        assert request.headers["content-type"].startswith("multipart/form-data")
        return httpx.Response(
            200,
            json={
                "success": True,
                "text": "привет",
                "language": "ru",
                "transcriber": "faster_whisper",
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        stt = SttClient("http://stt:9000", client=client)
        assert await stt.transcribe(b"audio") == "привет"
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_stt_client_reports_service_error():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "error": "no speech"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        stt = SttClient("http://stt:9000", client=client)
        with pytest.raises(SttError, match="no speech"):
            await stt.transcribe(b"audio")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_voice_message_is_transcribed_and_sent_to_session():
    from gateway.forum.voice import handle_forum_voice

    status = Mock()
    status.edit_text = AsyncMock()
    message = Mock()
    message.message_thread_id = 10
    message.voice = Mock()
    message.voice.file_size = 1000
    telegram_file = Mock()
    telegram_file.download_as_bytearray = AsyncMock(return_value=bytearray(b"audio"))
    message.voice.get_file = AsyncMock(return_value=telegram_file)
    message.reply_text = AsyncMock(return_value=status)

    update = Mock()
    update.effective_chat = SimpleNamespace(id=-100)
    update.effective_message = message

    store = Mock()
    store.get_by_thread = AsyncMock(
        return_value=SimpleNamespace(state="active", session_id="sess-1")
    )
    stt_instance = Mock()
    stt_instance.transcribe = AsyncMock(return_value="привет")

    with (
        patch("gateway.forum.voice.get_config", return_value=make_config()),
        patch("gateway.forum.voice.authorized", return_value=True),
        patch("gateway.forum.voice.rate_limited", return_value=False),
        patch("gateway.forum.voice.get_topic_store", return_value=store),
        patch("gateway.forum.voice.SttClient", return_value=stt_instance),
        patch("gateway.forum.voice.send_prompt", new=AsyncMock()) as send_prompt,
    ):
        await handle_forum_voice(update, Mock())

    stt_instance.transcribe.assert_awaited_once()
    status.edit_text.assert_awaited_once_with("🎤 Расшифровка: привет")
    send_prompt.assert_awaited_once()
    assert send_prompt.await_args.kwargs["text"] == (
        "🎤 Голосовое сообщение (расшифровка):\nпривет"
    )
    assert send_prompt.await_args.kwargs["session_id"] == "sess-1"


def test_split_transcript_keeps_all_words():
    from gateway.forum.voice import _split_transcript

    text = " ".join(f"слово{i}" for i in range(1500))
    chunks = _split_transcript(text, limit=3900)
    assert len(chunks) > 1
    assert all(len(chunk) <= 3900 for chunk in chunks)
    assert " ".join(chunks).split() == text.split()


@pytest.mark.asyncio
async def test_long_voice_uses_duration_timeout_and_splits_display():
    from gateway.forum.voice import handle_forum_voice

    status = Mock()
    status.edit_text = AsyncMock()
    status.reply_text = AsyncMock()
    message = Mock()
    message.message_thread_id = 10
    message.voice = Mock()
    message.voice.file_size = 1000
    message.voice.duration = 300
    telegram_file = Mock()
    telegram_file.download_as_bytearray = AsyncMock(return_value=bytearray(b"audio"))
    message.voice.get_file = AsyncMock(return_value=telegram_file)
    message.reply_text = AsyncMock(return_value=status)

    update = Mock()
    update.effective_chat = SimpleNamespace(id=-100)
    update.effective_message = message

    store = Mock()
    store.get_by_thread = AsyncMock(
        return_value=SimpleNamespace(state="active", session_id="sess-1")
    )
    long_text = " ".join(f"слово{i}" for i in range(1200))
    stt_instance = Mock()
    stt_instance.transcribe = AsyncMock(return_value=long_text)
    stt_cls = Mock(return_value=stt_instance)

    with (
        patch("gateway.forum.voice.get_config", return_value=make_config()),
        patch("gateway.forum.voice.authorized", return_value=True),
        patch("gateway.forum.voice.rate_limited", return_value=False),
        patch("gateway.forum.voice.get_topic_store", return_value=store),
        patch("gateway.forum.voice.SttClient", new=stt_cls),
        patch("gateway.forum.voice.send_prompt", new=AsyncMock()) as send_prompt,
    ):
        await handle_forum_voice(update, Mock())

    assert stt_cls.call_args.kwargs["timeout"] == 630
    status.edit_text.assert_awaited_once()
    assert status.edit_text.await_args.args[0].startswith("🎤 Расшифровка (1/")
    assert status.reply_text.await_count >= 1
    assert send_prompt.await_args.kwargs["text"] == (
        "🎤 Голосовое сообщение (расшифровка):\n" + long_text
    )


@pytest.mark.asyncio
async def test_voice_message_in_general_is_rejected():
    from gateway.forum.voice import handle_forum_voice

    message = Mock()
    message.message_thread_id = 1
    message.reply_text = AsyncMock()

    update = Mock()
    update.effective_chat = SimpleNamespace(id=-100)
    update.effective_message = message

    with (
        patch("gateway.forum.voice.get_config", return_value=make_config()),
        patch("gateway.forum.voice.authorized", return_value=True),
        patch("gateway.forum.voice.rate_limited", return_value=False),
    ):
        await handle_forum_voice(update, Mock())

    text = message.reply_text.await_args.args[0]
    assert "темах сессий" in text
