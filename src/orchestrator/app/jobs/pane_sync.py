"""Background job that follows OpenCode session switches inside Herdr panes."""

import asyncio
import logging

from app.db.session import SessionLocal
from app.services.pane_sync import PaneSyncService

logger = logging.getLogger(__name__)


async def _sync_panes() -> None:
    db = SessionLocal()
    service = PaneSyncService(db)
    try:
        changed = await service.sync()
        if changed:
            logger.info("pane_sync_changed count=%s", len(changed))
    finally:
        for adapter in service.runtime._adapters.values():
            try:
                await adapter.close()
            except Exception:  # noqa: BLE001
                pass
        db.close()


def run_pane_sync_job() -> None:
    """Entry point for APScheduler."""
    try:
        asyncio.run(_sync_panes())
    except Exception as exc:  # noqa: BLE001
        logger.error("pane_sync_job_failed error=%s", exc, exc_info=True)
