"""Files exchanged between the owner in Telegram and OpenCode sessions.

Inbound files land in a per-session inbox on the orchestrator host and are
referenced by absolute path in the prompt.  Outbound files are staged under a
one-time token so the gateway can fetch them without exposing the working
directory.
"""

from __future__ import annotations

import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Optional

from app.core.config import settings

INBOX = "inbox"
OUTBOX = "outbox"

# Files the agent may send back.  Archives and office documents are expected;
# executables and scripts are not in the list on purpose.
ALLOWED_EXTENSIONS = {
    ".pdf", ".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx", ".rtf",
    ".txt", ".md", ".csv", ".json", ".log",
    ".zip", ".7z", ".tar", ".gz",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg",
    ".step", ".stp", ".kicad_pcb", ".kicad_sch", ".gbr", ".drl",
}

_SAFE_NAME_RE = re.compile(r"[^\w. ()\[\]-]+", re.UNICODE)
_COMPONENT_RE = re.compile(r"[^A-Za-z0-9._-]+")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class FileServiceError(ValueError):
    """Rejection that is safe to show to the owner."""


def _root() -> Path:
    root = Path(settings.files_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _component(value: str) -> str:
    cleaned = _COMPONENT_RE.sub("_", value or "")
    cleaned = cleaned.strip("._")[:100]
    return cleaned if cleaned not in ("", ".", "..") else "session"


def _filename(value: str) -> str:
    name = Path(value or "file").name
    cleaned = _SAFE_NAME_RE.sub("_", name).strip(" .")
    if cleaned in ("", ".", ".."):
        return "file"
    return cleaned[:120]


def _limit_bytes(value: int) -> int:
    return max(1, int(value)) * 1024 * 1024


class FileService:
    """Store inbound files and stage outbound ones."""

    # ------------------------------------------------------------------
    # Inbound: Telegram -> agent
    # ------------------------------------------------------------------

    def save_inbox(self, session, name: str, data: bytes) -> dict:
        self._ensure_local(session)
        if not data:
            raise FileServiceError("Файл пустой.")
        limit = _limit_bytes(settings.files_max_inbox_mb)
        if len(data) > limit:
            raise FileServiceError(
                f"Файл больше {settings.files_max_inbox_mb} МБ."
            )

        folder = _root() / INBOX / _component(session.id)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{secrets.token_hex(4)}-{_filename(name)}"
        target.write_bytes(data)
        return {
            "path": str(target),
            "name": target.name,
            "size": len(data),
        }

    # ------------------------------------------------------------------
    # Outbound: agent -> Telegram
    # ------------------------------------------------------------------

    def stage_outbound(
        self, session, path: str, caption: Optional[str]
    ) -> dict:
        self._ensure_local(session)
        if not path or "\x00" in path or path.startswith("-"):
            raise FileServiceError("Некорректный путь к файлу.")

        working = Path(session.working_dir or ".").expanduser()
        try:
            working = working.resolve(strict=True)
        except FileNotFoundError:
            raise FileServiceError("Рабочая папка сессии недоступна.")

        source = Path(path).expanduser()
        if not source.is_absolute():
            source = working / source
        try:
            resolved = source.resolve(strict=True)
        except FileNotFoundError:
            raise FileServiceError(f"Файл не найден: {path}")

        if not resolved.is_file():
            raise FileServiceError("Нужен обычный файл, не каталог.")
        if resolved != working and working not in resolved.parents:
            raise FileServiceError("Файл вне рабочей папки сессии.")

        suffix = resolved.suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise FileServiceError(
                f"Тип файла {suffix or '?'} не разрешён для отправки."
            )
        if resolved.stat().st_size > _limit_bytes(settings.files_max_outbox_mb):
            raise FileServiceError(
                f"Файл больше {settings.files_max_outbox_mb} МБ."
            )

        token = secrets.token_urlsafe(24)
        folder = _root() / OUTBOX / token
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / _filename(resolved.name)
        shutil.copy2(resolved, target)
        return {
            "token": token,
            "name": target.name,
            "size": target.stat().st_size,
            "caption": (caption or "").strip()[:1000],
        }

    def stage_outbound_bytes(
        self, session, name: str, caption: Optional[str], data: bytes
    ) -> dict:
        """Stage bytes uploaded by the plugin running on the session machine."""
        if not data:
            raise FileServiceError("Файл пустой.")
        if len(data) > _limit_bytes(settings.files_max_outbox_mb):
            raise FileServiceError(
                f"Файл больше {settings.files_max_outbox_mb} МБ."
            )
        safe = _filename(name)
        suffix = Path(safe).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise FileServiceError(
                f"Тип файла {suffix or '?'} не разрешён для отправки."
            )

        token = secrets.token_urlsafe(24)
        folder = _root() / OUTBOX / token
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / safe
        target.write_bytes(data)
        return {
            "token": token,
            "name": target.name,
            "size": len(data),
            "caption": (caption or "").strip()[:1000],
        }

    def open_outbound(self, token: str) -> tuple[Path, str]:
        if not _TOKEN_RE.fullmatch(token or ""):
            raise FileServiceError("Некорректная ссылка на файл.")
        folder = _root() / OUTBOX / token
        if not folder.is_dir():
            raise FileServiceError("Файл не найден или срок ссылки истёк.")
        files = [item for item in folder.iterdir() if item.is_file()]
        if not files:
            raise FileServiceError("Файл не найден или срок ссылки истёк.")
        path = files[0]
        if time.time() - path.stat().st_mtime > settings.files_token_ttl_seconds:
            shutil.rmtree(folder, ignore_errors=True)
            raise FileServiceError("Срок ссылки на файл истёк.")
        return path, path.name

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_local(session) -> None:
        expected = settings.files_local_machine_id
        if expected and session.owner_machine_id != expected:
            raise FileServiceError(
                "Файлы пока поддерживаются только для сессий на "
                f"{expected}."
            )
