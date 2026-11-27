"""Local faster-whisper service for the Herdr gateway.

Runs on the machine that hosts the gateway (gateway-host by default).  The
gateway calls ``POST /transcribe`` with the Telegram voice file and receives
the same JSON shape as the shared example.com STT router.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("herdr-stt")
logging.basicConfig(level=logging.INFO)

MODEL_SIZE = os.getenv("HERDR_STT_MODEL", "small")
DEVICE = os.getenv("HERDR_STT_DEVICE", "cpu")
COMPUTE_TYPE = os.getenv("HERDR_STT_COMPUTE_TYPE", "int8")
DEFAULT_LANGUAGE = os.getenv("HERDR_STT_LANGUAGE", "ru")
HOST = os.getenv("HERDR_STT_HOST", "127.0.0.1")
PORT = int(os.getenv("HERDR_STT_PORT", "9005"))
HOTWORDS = os.getenv("HERDR_STT_HOTWORDS", "")
HOTWORDS_FILE = os.getenv(
    "HERDR_STT_HOTWORDS_FILE",
    str(Path.home() / ".config" / "herdr-stt" / "hotwords.txt"),
)


def _hotwords() -> str:
    """Domain terms to bias decoding; one per line or comma separated."""
    if HOTWORDS.strip():
        return HOTWORDS.strip()
    try:
        lines = Path(HOTWORDS_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return ", ".join(line.strip() for line in lines if line.strip())

app = FastAPI(title="Herdr faster-whisper STT")
_model = None
# CTranslate2/WhisperModel is not safe to call concurrently from multiple
# threadpool workers.  Serialize transcriptions; the gateway already sends one
# voice message per request, but several topics can arrive at once.
_model_lock = threading.Lock()


def _load_model():
    global _model
    from faster_whisper import WhisperModel

    _model = WhisperModel(
        MODEL_SIZE,
        device=DEVICE,
        compute_type=COMPUTE_TYPE,
        num_workers=1,
    )
    logger.info(
        "model_loaded model=%s device=%s compute=%s",
        MODEL_SIZE,
        DEVICE,
        COMPUTE_TYPE,
    )


@app.on_event("startup")
async def startup() -> None:
    await run_in_threadpool(_load_model)


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok" if _model is not None else "loading",
        "transcriber": "faster_whisper",
        "model_size": MODEL_SIZE,
        "device": DEVICE,
        "compute_type": COMPUTE_TYPE,
    }


def _transcribe(path: str, language: str) -> dict:
    started = time.monotonic()
    hotwords = _hotwords()
    with _model_lock:
        segments, info = _model.transcribe(
            path,
            language=language,
            beam_size=5,
            vad_filter=True,
            hotwords=hotwords or None,
        )
        parts = [segment.text.strip() for segment in segments]
    text = " ".join(part for part in parts if part).strip()
    elapsed = time.monotonic() - started
    logger.info(
        "transcribe_done language=%s audio=%.1fs elapsed=%.1fs segments=%s chars=%s hotwords=%s",
        info.language,
        info.duration,
        elapsed,
        len(parts),
        len(text),
        bool(hotwords),
    )
    if elapsed > 60:
        logger.warning(
            "transcribe_slow audio=%.1fs elapsed=%.1fs; raise gateway stt.timeout",
            info.duration,
            elapsed,
        )
    return {
        "text": text,
        "language": info.language,
        "duration": info.duration,
        "elapsed": round(elapsed, 2),
        "segments": len(parts),
    }


@app.post("/transcribe")
async def transcribe(
    audio: UploadFile = File(...),
    language: Optional[str] = Query(None),
    transcriber: Optional[str] = Query(None),
) -> dict:
    if transcriber and transcriber != "faster_whisper":
        raise HTTPException(status_code=400, detail="Only faster_whisper is supported")
    if _model is None:
        raise HTTPException(status_code=503, detail="Model is still loading")

    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio")
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio is too large")

    suffix = os.path.splitext(audio.filename or "voice.ogg")[1] or ".ogg"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
        handle.write(data)
        path = handle.name
    try:
        result = await run_in_threadpool(
            _transcribe, path, language or DEFAULT_LANGUAGE
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not result["text"]:
        raise HTTPException(status_code=422, detail="No speech recognized")
    return {
        "success": True,
        "transcriber": "faster_whisper",
        **result,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT)
