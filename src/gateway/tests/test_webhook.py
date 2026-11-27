"""Tests for webhook update queue and deduplication."""

import asyncio
from types import SimpleNamespace

import pytest

from gateway.db import Database
from gateway.webhook import WebhookProcessor


class FakeApplication:
    def __init__(self):
        self.processed = []
        self.done = asyncio.Event()

    async def process_update(self, update):
        self.processed.append(update.update_id)
        self.done.set()


async def make_db():
    db = Database(":memory:")
    await db.create_tables()
    return db


@pytest.mark.asyncio
async def test_webhook_processes_update_once():
    db = await make_db()
    application = FakeApplication()
    processor = WebhookProcessor(application, db)
    await processor.start()
    try:
        await processor.enqueue(SimpleNamespace(update_id=101))
        await asyncio.wait_for(application.done.wait(), timeout=1)

        await processor.enqueue(SimpleNamespace(update_id=101))
        await asyncio.sleep(0.05)

        assert application.processed == [101]
        assert await processor._is_processed(101) is True
    finally:
        await processor.stop()
        await db.close()


@pytest.mark.asyncio
async def test_webhook_rejects_update_without_id():
    db = await make_db()
    processor = WebhookProcessor(FakeApplication(), db)
    with pytest.raises(ValueError):
        await processor.enqueue(SimpleNamespace())
    await db.close()
