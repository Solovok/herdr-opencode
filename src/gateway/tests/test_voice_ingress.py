"""Tests for the watch voice ingress."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import VoiceIngressConfig, VoiceTargetConfig
from gateway.db import Database
from gateway.db.models import VoiceMessage
from gateway.voice_ingress import (
    VoiceIngressError,
    VoiceIngressService,
    parse_wav,
)

SESSION_ID = "sess-psycho"


def make_wav(
    seconds: float = 1.0,
    *,
    rate: int = 16000,
    channels: int = 1,
    bits: int = 16,
    audio_format: int = 1,
) -> bytes:
    frames = int(rate * seconds)
    payload = b"\x00" * (frames * channels * (bits // 8))
    block_align = channels * (bits // 8)
    byte_rate = rate * block_align
    fmt = (
        b"fmt "
        + (16).to_bytes(4, "little")
        + audio_format.to_bytes(2, "little")
        + channels.to_bytes(2, "little")
        + rate.to_bytes(4, "little")
        + byte_rate.to_bytes(4, "little")
        + block_align.to_bytes(2, "little")
        + bits.to_bytes(2, "little")
    )
    data = b"data" + len(payload).to_bytes(4, "little") + payload
    body = b"WAVE" + fmt + data
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def make_config(tmp_path, *, targets=None):
    return SimpleNamespace(
        voice_ingress=VoiceIngressConfig(
            enabled=True,
            token="secret",
            session_id=None if targets else SESSION_ID,
            targets=targets or [],
            source="test",
            max_bytes=2_000_000,
            max_seconds=61.0,
            min_seconds=0.2,
            store_dir=str(tmp_path / "voice"),
            reply_channel="session",
        ),
        stt=SimpleNamespace(
            resolved_service_url="http://stt",
            language="ru",
            transcriber="faster_whisper",
            timeout=60,
        ),
        state=SimpleNamespace(db_path=str(tmp_path / "state.db")),
    )


async def make_service(tmp_path, on_transcript=None):
    db = Database(":memory:")
    await db.create_tables()
    orchestrator = AsyncMock()
    service = VoiceIngressService(
        db, make_config(tmp_path), orchestrator, on_transcript=on_transcript
    )
    return service, db, orchestrator


async def wait_status(db, voice_id, expected, timeout=2.0):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        async with db.get_session() as session:
            row = await session.get(VoiceMessage, voice_id)
        if row is not None and row.status == expected:
            return row
        await asyncio.sleep(0.02)
    raise AssertionError(f"voice {voice_id} did not reach {expected}")


def test_parse_wav_accepts_watch_contract():
    duration = parse_wav(make_wav(1.5), min_seconds=0.2, max_seconds=61)
    assert abs(duration - 1.5) < 0.01


@pytest.mark.parametrize(
    "wav",
    [
        b"not a wav",
        make_wav(1, channels=2),
        make_wav(1, bits=8),
        make_wav(1, rate=8000),
        make_wav(0.1),
    ],
)
def test_parse_wav_rejects_bad_input(wav):
    with pytest.raises(VoiceIngressError):
        parse_wav(wav, min_seconds=0.2, max_seconds=61)


def test_parse_wav_rejects_too_long():
    with pytest.raises(VoiceIngressError, match="длиннее"):
        parse_wav(make_wav(62), min_seconds=0.2, max_seconds=61)


@pytest.mark.asyncio
async def test_accept_is_idempotent(tmp_path):
    service, db, _ = await make_service(tmp_path)
    wav = make_wav(1)
    sha = "a" * 64

    assert await service.accept("id-1", wav, sha, 1.0, session_id=SESSION_ID) == "accepted"
    assert await service.accept("id-1", wav, sha, 1.0, session_id=SESSION_ID) == "duplicate"
    assert await service.accept("id-1", b"other", "b" * 64, 1.0, session_id=SESSION_ID) == "conflict"

    assert (service.store_dir / "id-1.wav").read_bytes() == wav
    await service.close()
    await db.close()


@pytest.mark.asyncio
async def test_processing_sends_transcript_to_session(tmp_path, monkeypatch):
    service, db, orchestrator = await make_service(tmp_path)

    class FakeStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            assert audio.startswith(b"RIFF")
            return "привет, это тест"

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FakeStt)

    await service.accept("id-2", make_wav(1), "c" * 64, 1.0, session_id=SESSION_ID)
    row = await wait_status(db, "id-2", "completed")

    assert row.transcript == "привет, это тест"
    orchestrator.send_message.assert_awaited_once()
    kwargs = orchestrator.send_message.await_args.kwargs
    assert kwargs["request_id"] == "voice:id-2"
    assert kwargs["actor"] == "voice"
    assert "привет, это тест" in orchestrator.send_message.await_args.args[1]
    await db.close()


@pytest.mark.asyncio
async def test_processing_posts_transcript_notice(tmp_path, monkeypatch):
    notices = []

    async def on_transcript(session_id, text):
        notices.append((session_id, text))

    service, db, _ = await make_service(
        tmp_path, on_transcript=on_transcript
    )

    class FakeStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            return "текст для чата"

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FakeStt)

    await service.accept("id-5", make_wav(1), "f" * 64, 1.0, session_id=SESSION_ID)
    await wait_status(db, "id-5", "completed")

    assert notices == [(SESSION_ID, "текст для чата")]
    await db.close()


@pytest.mark.asyncio
async def test_notice_failure_does_not_fail_message(tmp_path, monkeypatch):
    async def broken(session_id, text):
        raise RuntimeError("telegram is down")

    service, db, _ = await make_service(tmp_path, on_transcript=broken)

    class FakeStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            return "всё равно доставлено"

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FakeStt)

    await service.accept("id-6", make_wav(1), "a1" * 32, 1.0, session_id=SESSION_ID)
    row = await wait_status(db, "id-6", "completed")
    assert row.transcript == "всё равно доставлено"
    await db.close()


@pytest.mark.asyncio
async def test_processing_marks_failure(tmp_path, monkeypatch):
    service, db, _ = await make_service(tmp_path)

    class FailingStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            raise RuntimeError("stt is down")

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FailingStt)

    await service.accept("id-3", make_wav(1), "d" * 64, 1.0, session_id=SESSION_ID)
    row = await wait_status(db, "id-3", "failed")

    assert "stt is down" in (row.error or "")
    await db.close()


@pytest.mark.asyncio
async def test_resume_requeues_pending(tmp_path, monkeypatch):
    service, db, _ = await make_service(tmp_path)

    class FakeStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            return "после рестарта"

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FakeStt)

    async with db.get_session() as session:
        session.add(
            VoiceMessage(
                id="id-4",
                sha256="e" * 64,
                size=100,
                duration=1.0,
                session_id=SESSION_ID,
                status="accepted",
            )
        )
        await session.commit()
    (service.store_dir / "id-4.wav").write_bytes(make_wav(1))

    await service.resume()
    row = await wait_status(db, "id-4", "completed")
    assert row.transcript == "после рестарта"
    await db.close()


@pytest.mark.asyncio
async def test_single_legacy_target(tmp_path):
    service, db, _ = await make_service(tmp_path)

    assert service.targets_payload() == {
        "default": "default",
        "targets": [{"id": "default", "label": "Агент"}],
    }
    assert service.resolve_target(None) == SESSION_ID
    await db.close()


@pytest.mark.asyncio
async def test_multiple_targets_and_unknown(tmp_path):
    config = make_config(
        tmp_path,
        targets=[
            VoiceTargetConfig(id="psycho", label="Психо", session_id="sess-1"),
            VoiceTargetConfig(id="work", label="Работа", session_id="sess-2"),
        ],
    )
    db = Database(":memory:")
    await db.create_tables()
    service = VoiceIngressService(db, config, AsyncMock())

    assert service.targets_payload()["default"] == "psycho"
    assert service.resolve_target("work") == "sess-2"
    assert service.resolve_target(None) == "sess-1"
    with pytest.raises(VoiceIngressError, match="Неизвестный"):
        service.resolve_target("nope")
    await db.close()


@pytest.mark.asyncio
async def test_attach_reply_to_latest_completed(tmp_path, monkeypatch):
    service, db, orchestrator = await make_service(tmp_path)

    class FakeStt:
        def __init__(self, *args, **kwargs):
            pass

        async def transcribe(self, audio, **kwargs):
            return "вопрос"

    monkeypatch.setattr("gateway.voice_ingress.SttClient", FakeStt)

    await service.accept("id-7", make_wav(1), "77" * 32, 1.0, session_id=SESSION_ID)
    await wait_status(db, "id-7", "completed")

    await service.attach_reply(SESSION_ID, "ответ агента")
    async with db.get_session() as session:
        row = await session.get(VoiceMessage, "id-7")
    assert row.reply_text == "ответ агента"

    # A second answer must not overwrite the attached one.
    await service.attach_reply(SESSION_ID, "другой ответ")
    async with db.get_session() as session:
        row = await session.get(VoiceMessage, "id-7")
    assert row.reply_text == "ответ агента"
    await db.close()
