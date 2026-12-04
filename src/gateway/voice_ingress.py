"""HTTP ingress for the Solovok watch voice agent.

The watch posts raw 16 kHz mono PCM WAV with a bearer token and an
``Idempotency-Key``.  The file is stored durably, the HTTP answer is sent
immediately, and transcription plus delivery to the session happen in the
background.  The same STT service as Telegram voice messages is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Optional

from sqlalchemy import select

from .client import OrchestratorClient, SttClient
from .config import Config
from .db import Database
from .db.models import VoiceMessage
from .logging_setup import get_logger

logger = get_logger(__name__)

WAV_HEADER_MIN = 44
SAMPLE_RATE = 16_000
CHANNELS = 1
BITS = 16
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * (BITS // 8)


class VoiceIngressError(ValueError):
    """Invalid ingress request; the message is safe to show to the device."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def parse_wav(data: bytes, *, min_seconds: float, max_seconds: float) -> float:
    """Validate the watch WAV contract and return its duration in seconds."""
    if len(data) < WAV_HEADER_MIN:
        raise VoiceIngressError("Файл слишком короткий для WAV.")
    if data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise VoiceIngressError("Ожидается RIFF/WAVE.")

    fmt: Optional[tuple[int, int, int, int]] = None
    data_size: Optional[int] = None
    position = 12
    while position + 8 <= len(data):
        chunk_id = data[position : position + 4]
        size = int.from_bytes(data[position + 4 : position + 8], "little")
        body = position + 8
        if chunk_id == b"fmt ":
            if size < 16 or body + 16 > len(data):
                raise VoiceIngressError("Некорректный fmt-чанк.")
            fmt = (
                int.from_bytes(data[body : body + 2], "little"),
                int.from_bytes(data[body + 2 : body + 4], "little"),
                int.from_bytes(data[body + 4 : body + 8], "little"),
                int.from_bytes(data[body + 14 : body + 16], "little"),
            )
        elif chunk_id == b"data":
            if body > len(data):
                raise VoiceIngressError("Некорректный data-чанк.")
            data_size = min(size, len(data) - body)
        if size == 0xFFFFFFFF:
            break
        position = body + size + (size & 1)

    if fmt is None:
        raise VoiceIngressError("В WAV нет fmt-чанка.")
    if data_size is None:
        raise VoiceIngressError("В WAV нет data-чанка.")
    if fmt != (1, CHANNELS, SAMPLE_RATE, BITS):
        raise VoiceIngressError(
            "Нужен PCM mono 16 kHz 16 bit "
            f"(получено format={fmt[0]}, channels={fmt[1]}, "
            f"rate={fmt[2]}, bits={fmt[3]})."
        )

    duration = data_size / BYTES_PER_SECOND
    if duration < min_seconds:
        raise VoiceIngressError("Запись слишком короткая.")
    if duration > max_seconds:
        raise VoiceIngressError(
            f"Запись длиннее {max_seconds:.0f} с ({duration:.1f} с)."
        )
    return duration


class VoiceIngressService:
    """Durable inbox plus background transcription for watch audio."""

    def __init__(
        self,
        db: Database,
        config: Config,
        orchestrator: OrchestratorClient,
        on_transcript: Optional[Callable[[str, str], Awaitable[None]]] = None,
    ):
        self.db = db
        self.config = config
        self.orchestrator = orchestrator
        self.on_transcript = on_transcript
        self.ingress = config.voice_ingress
        self.targets = self.ingress.resolved_targets()
        self.default_target = self._pick_default()
        base = self.ingress.store_dir
        if not base:
            base = str(Path(config.state.db_path).expanduser().parent / "voice")
        self.store_dir = Path(base).expanduser()
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: set[asyncio.Task] = set()
        self._locks: dict[str, asyncio.Lock] = {}

    def _pick_default(self) -> str:
        wanted = self.ingress.default_target
        if wanted and any(item.id == wanted for item in self.targets):
            return wanted
        return self.targets[0].id if self.targets else ""

    def targets_payload(self) -> dict:
        """Labels only: session ids must not leak to the watch."""
        return {
            "default": self.default_target,
            "targets": [
                {"id": item.id, "label": item.label} for item in self.targets
            ],
        }

    def resolve_target(self, target_id: Optional[str]) -> str:
        """Return the session id for a target, or the default one."""
        if not self.targets:
            raise VoiceIngressError(
                "Voice ingress has no targets configured.", 503
            )
        wanted = (target_id or self.default_target or "").strip()
        for item in self.targets:
            if item.id == wanted:
                return item.session_id
        raise VoiceIngressError(f"Неизвестный адресат: {wanted}")

    # ------------------------------------------------------------------
    # Ingress
    # ------------------------------------------------------------------

    def _path(self, voice_id: str) -> Path:
        return self.store_dir / f"{voice_id}.wav"

    async def accept(
        self,
        voice_id: str,
        data: bytes,
        sha256: str,
        duration: float,
        *,
        session_id: str,
    ) -> str:
        """Store a new message; return accepted / duplicate / conflict."""
        async with self.db.get_session() as session:
            existing = await session.get(VoiceMessage, voice_id)
            if existing is not None:
                return "duplicate" if existing.sha256 == sha256 else "conflict"

            path = self._path(voice_id)
            temporary = path.with_suffix(".wav.tmp")
            temporary.write_bytes(data)
            os.replace(temporary, path)

            session.add(
                VoiceMessage(
                    id=voice_id,
                    sha256=sha256,
                    size=len(data),
                    duration=duration,
                    session_id=session_id,
                    status="accepted",
                )
            )
            await session.commit()

        self._schedule(voice_id)
        logger.info(
            "voice_ingress_accepted",
            voice_id=voice_id,
            size=len(data),
            duration=round(duration, 2),
            source=self.ingress.source,
        )
        return "accepted"

    async def close(self) -> None:
        """Cancel background work (shutdown and tests)."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    async def get(self, voice_id: str) -> Optional[VoiceMessage]:
        async with self.db.get_session() as session:
            return await session.get(VoiceMessage, voice_id)

    async def attach_reply(self, session_id: str, text: str) -> None:
        """Attach the first assistant answer to the latest pending voice message.

        The orchestrator does not return the answer from ``send_message``, so
        the answer is matched by session and arrival order.  Only the latest
        completed message without a reply, and only for a short window, is
        eligible.
        """
        if not (text or "").strip():
            return
        cutoff = datetime.utcnow() - timedelta(minutes=15)
        async with self.db.get_session() as session:
            result = await session.execute(
                select(VoiceMessage)
                .where(
                    VoiceMessage.session_id == session_id,
                    VoiceMessage.status == "completed",
                    VoiceMessage.reply_text.is_(None),
                    VoiceMessage.updated_at >= cutoff,
                )
                .order_by(VoiceMessage.created_at.desc())
                .limit(1)
            )
            row = result.scalar_one_or_none()
            if row is None:
                return
            row.reply_text = text
            await session.commit()
            logger.info(
                "voice_reply_attached",
                voice_id=row.id,
                session_id=session_id,
                chars=len(text),
            )

    async def resume(self) -> None:
        """Requeue messages that were accepted but never finished."""
        async with self.db.get_session() as session:
            result = await session.execute(
                select(VoiceMessage).where(
                    VoiceMessage.status.in_(("accepted", "processing"))
                )
            )
            pending = list(result.scalars().all())
        for row in pending:
            self._schedule(row.id)
        if pending:
            logger.info("voice_ingress_resumed", count=len(pending))

    # ------------------------------------------------------------------
    # Background processing
    # ------------------------------------------------------------------

    def _schedule(self, voice_id: str) -> None:
        task = asyncio.create_task(
            self._process(voice_id), name=f"voice-{voice_id}"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _process(self, voice_id: str) -> None:
        lock = self._locks.setdefault(voice_id, asyncio.Lock())
        async with lock:
            async with self.db.get_session() as session:
                row = await session.get(VoiceMessage, voice_id)
                if row is None or row.status not in ("accepted", "processing"):
                    return
                row.status = "processing"
                await session.commit()
                session_id = row.session_id
                duration = row.duration

            started = time.monotonic()
            try:
                data = self._path(voice_id).read_bytes()
                timeout = min(900.0, max(60.0, duration * 2 + 30))
                client = SttClient(
                    self.config.stt.resolved_service_url,
                    language=self.config.stt.language,
                    transcriber=self.config.stt.transcriber,
                    timeout=timeout,
                )
                text = await client.transcribe(
                    data,
                    filename=f"{voice_id}.wav",
                    content_type="audio/wav",
                )
                prompt = f"🎤 Голосовое сообщение (расшифровка):\n{text}"
                await self.orchestrator.send_message(
                    session_id,
                    prompt,
                    request_id=f"voice:{voice_id}",
                    actor="voice",
                )
                async with self.db.get_session() as session:
                    row = await session.get(VoiceMessage, voice_id)
                    if row is not None:
                        row.status = "completed"
                        row.transcript = text
                        row.error = None
                        await session.commit()

                if self.on_transcript is not None:
                    try:
                        await self.on_transcript(session_id, text)
                    except Exception as exc:  # noqa: BLE001 - notice is best effort
                        logger.warning(
                            "voice_transcript_notice_failed",
                            voice_id=voice_id,
                            session_id=session_id,
                            error=str(exc),
                        )
                logger.info(
                    "voice_ingress_completed",
                    voice_id=voice_id,
                    session_id=session_id,
                    seconds=round(duration, 2),
                    elapsed=round(time.monotonic() - started, 2),
                    chars=len(text),
                )
            except Exception as exc:  # noqa: BLE001
                async with self.db.get_session() as session:
                    row = await session.get(VoiceMessage, voice_id)
                    if row is not None:
                        row.status = "failed"
                        row.error = str(exc)[:2000]
                        await session.commit()
                logger.error(
                    "voice_ingress_failed",
                    voice_id=voice_id,
                    session_id=session_id,
                    error=str(exc),
                    exc_info=True,
                )
