"""Client for the shared speech-to-text router."""

from __future__ import annotations

from typing import Optional

import httpx


class SttError(Exception):
    """Speech-to-text request failed."""


class SttClient:
    """Call the existing STT router used by the example.com services."""

    def __init__(
        self,
        base_url: str,
        *,
        language: str = "ru",
        transcriber: Optional[str] = "faster_whisper",
        timeout: float = 60.0,
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.language = language
        self.transcriber = transcriber
        self.timeout = timeout
        self._client = client

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "voice.ogg",
        content_type: str = "audio/ogg",
    ) -> str:
        params: dict[str, str] = {}
        if self.language:
            params["language"] = self.language
        if self.transcriber:
            params["transcriber"] = self.transcriber

        files = {"audio": (filename, audio, content_type)}
        try:
            if self._client is not None:
                response = await self._client.post(
                    f"{self.base_url}/transcribe", params=params, files=files
                )
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/transcribe", params=params, files=files
                    )
        except httpx.HTTPError as exc:
            raise SttError(f"STT service unavailable: {exc}") from exc

        if response.status_code >= 400:
            raise SttError(f"STT service error {response.status_code}: {response.text[:300]}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise SttError("STT service returned invalid JSON") from exc

        if not payload.get("success"):
            raise SttError(payload.get("error") or "STT transcription failed")
        text = (payload.get("text") or "").strip()
        if not text:
            raise SttError("STT returned empty text")
        return text
