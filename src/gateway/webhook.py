"""Telegram webhook transport: serialized processing and update deduplication."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import delete, select
from telegram import Update
from telegram.ext import Application

from .db import Database
from .db.models import ProcessedUpdate
from .logging_setup import get_logger

logger = get_logger(__name__)

DEDUP_RETENTION_DAYS = 7
DEFAULT_QUEUE_SIZE = 1000


class WebhookProcessor:
    """Queue Telegram updates so the webhook can answer 200 immediately.

    PTB's :meth:`Application.process_update` is not safe to run concurrently
    for one application, so updates are processed by a single worker.  The
    ``update_id`` is persisted to survive gateway restarts and Telegram
    redeliveries.
    """

    def __init__(
        self,
        application: Application,
        db: Database,
        queue_size: int = DEFAULT_QUEUE_SIZE,
    ):
        self.application = application
        self.db = db
        self.queue: asyncio.Queue[Update] = asyncio.Queue(maxsize=queue_size)
        self._inflight: set[int] = set()
        self._task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._worker())
        logger.info("webhook_processor_started")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("webhook_processor_stopped")

    async def enqueue(self, update: Update) -> bool:
        """Accept an update once.  Raises ``asyncio.QueueFull`` when busy."""
        update_id = getattr(update, "update_id", None)
        if update_id is None:
            raise ValueError("Update without update_id")
        if update_id in self._inflight:
            return True
        if await self._is_processed(update_id):
            return True

        self._inflight.add(update_id)
        try:
            self.queue.put_nowait(update)
        except asyncio.QueueFull:
            self._inflight.discard(update_id)
            raise
        return True

    async def _worker(self) -> None:
        while self._running:
            update = await self.queue.get()
            update_id = getattr(update, "update_id", None)
            try:
                await self.application.process_update(update)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad update must not stop the worker
                logger.error(
                    "webhook_update_failed",
                    update_id=update_id,
                    error=str(exc),
                    exc_info=True,
                )
            finally:
                if update_id is not None:
                    await self._mark_processed(update_id)
                    self._inflight.discard(update_id)
                self.queue.task_done()

    async def _is_processed(self, update_id: int) -> bool:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(ProcessedUpdate.update_id).where(
                    ProcessedUpdate.update_id == update_id
                )
            )
            return result.scalar_one_or_none() is not None

    async def _mark_processed(self, update_id: int) -> None:
        async with self.db.get_session() as session:
            if await session.get(ProcessedUpdate, update_id) is None:
                session.add(ProcessedUpdate(update_id=update_id))
            cutoff = datetime.utcnow() - timedelta(days=DEDUP_RETENTION_DAYS)
            await session.execute(
                delete(ProcessedUpdate).where(
                    ProcessedUpdate.processed_at < cutoff
                )
            )
            await session.commit()
