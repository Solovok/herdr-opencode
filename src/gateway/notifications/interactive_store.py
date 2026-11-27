"""Persistence for Telegram messages that carry permission/form buttons."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import select

from ..db import Database
from ..db.models import InteractiveMessage


class InteractiveMessageStore:
    """Remember which Telegram messages belong to a permission or form."""

    def __init__(self, db: Database):
        self.db = db

    async def record(
        self,
        *,
        kind: str,
        entity_id: str,
        session_id: str,
        chat_id: int,
        thread_id: Optional[int],
        message_id: int,
    ) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(InteractiveMessage).where(
                    InteractiveMessage.kind == kind,
                    InteractiveMessage.entity_id == entity_id,
                    InteractiveMessage.chat_id == chat_id,
                    InteractiveMessage.message_id == message_id,
                )
            )
            if result.scalar_one_or_none() is not None:
                return
            session.add(
                InteractiveMessage(
                    kind=kind,
                    entity_id=entity_id,
                    session_id=session_id,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    message_id=message_id,
                )
            )
            await session.commit()

    async def list_pending(
        self, kind: str, entity_id: str
    ) -> list[InteractiveMessage]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(InteractiveMessage).where(
                    InteractiveMessage.kind == kind,
                    InteractiveMessage.entity_id == entity_id,
                    InteractiveMessage.resolved_at.is_(None),
                )
            )
            return list(result.scalars().all())

    async def mark_resolved(self, kind: str, entity_id: str) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(InteractiveMessage).where(
                    InteractiveMessage.kind == kind,
                    InteractiveMessage.entity_id == entity_id,
                    InteractiveMessage.resolved_at.is_(None),
                )
            )
            now = datetime.utcnow()
            changed = False
            for record in result.scalars().all():
                record.resolved_at = now
                changed = True
            if changed:
                await session.commit()
