"""Persistence for Telegram forum topic bindings and per-topic state."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import delete, select

from ..db import Database
from ..db.models import SessionTopic, SuppressedSession, TopicState, TopicStatus


class TopicStore:
    """Async store for session topics and topic FSM state."""

    def __init__(self, db: Database):
        self.db = db

    async def get_by_thread(
        self, chat_id: int, thread_id: int
    ) -> Optional[SessionTopic]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(
                    SessionTopic.chat_id == chat_id,
                    SessionTopic.thread_id == thread_id,
                )
            )
            return result.scalar_one_or_none()

    async def get_by_session(self, session_id: str) -> Optional[SessionTopic]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            return result.scalar_one_or_none()

    async def list_active(self) -> list[SessionTopic]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.state == "active")
            )
            return list(result.scalars().all())

    async def reopen(self, session_id: str) -> Optional[SessionTopic]:
        """Bring an archived topic back to life after a session restore."""
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record is None:
                return None
            record.state = "active"
            record.closed_at = None
            await session.commit()
            await session.refresh(record)
            return record

    async def bind(
        self,
        *,
        chat_id: int,
        thread_id: int,
        session_id: str,
        title: str,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        pane_id: Optional[str] = None,
    ) -> SessionTopic:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = SessionTopic(
                    chat_id=chat_id,
                    thread_id=thread_id,
                    session_id=session_id,
                    title=title,
                    project_id=project_id,
                    machine_id=machine_id,
                    pane_id=pane_id,
                    state="active",
                )
                session.add(record)
            else:
                record.chat_id = chat_id
                record.thread_id = thread_id
                record.title = title
                record.project_id = project_id
                record.machine_id = machine_id
                record.pane_id = pane_id
                record.state = "active"
                record.closed_at = None
            await session.execute(
                delete(SuppressedSession).where(
                    SuppressedSession.session_id == session_id
                )
            )
            await session.commit()
            await session.refresh(record)
            return record

    async def rebind(
        self,
        *,
        old_session_id: str,
        new_session_id: str,
        title: str,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        pane_id: Optional[str] = None,
    ) -> Optional[SessionTopic]:
        """Point an existing topic at another logical session.

        The topic keeps its thread, the old session is suppressed so its
        late events do not fall back into General.  If the new session
        already had its own topic, that binding is removed first; callers
        should look it up beforehand if they want to close the duplicate
        Telegram topic.
        """
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(
                    SessionTopic.session_id == new_session_id
                )
            )
            duplicate = result.scalar_one_or_none()
            if duplicate is not None:
                await session.delete(duplicate)

            result = await session.execute(
                select(SessionTopic).where(
                    SessionTopic.session_id == old_session_id
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                await session.commit()
                return None

            record.session_id = new_session_id
            record.title = title
            record.project_id = project_id
            record.machine_id = machine_id
            record.pane_id = pane_id
            record.state = "active"
            record.closed_at = None

            await session.execute(
                delete(SuppressedSession).where(
                    SuppressedSession.session_id == new_session_id
                )
            )
            await session.merge(
                SuppressedSession(
                    session_id=old_session_id,
                    reason="pane_switched",
                    replaced_by=new_session_id,
                )
            )
            await session.commit()
            await session.refresh(record)
            return record

    async def remove(self, session_id: str) -> None:
        """Delete a topic binding (used when merging duplicate topics)."""
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record is not None:
                await session.delete(record)
                await session.commit()

    async def suppress(
        self, session_id: str, reason: str = "pane_switched", replaced_by: str = ""
    ) -> None:
        async with self.db.get_session() as session:
            await session.merge(
                SuppressedSession(
                    session_id=session_id,
                    reason=reason,
                    replaced_by=replaced_by or None,
                )
            )
            await session.commit()

    async def is_suppressed(self, session_id: str) -> bool:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SuppressedSession.session_id).where(
                    SuppressedSession.session_id == session_id
                )
            )
            return result.scalar_one_or_none() is not None

    async def update_title(self, thread_id: int, title: str) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.thread_id == thread_id)
            )
            record = result.scalar_one_or_none()
            if record:
                record.title = title
                await session.commit()

    async def update_pane(self, session_id: str, pane_id: Optional[str]) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record:
                record.pane_id = pane_id
                await session.commit()

    async def mark_closed(self, session_id: str) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(SessionTopic).where(SessionTopic.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record:
                record.state = "closed"
                record.closed_at = datetime.utcnow()
                await session.commit()

    async def set_status(
        self,
        *,
        chat_id: int,
        thread_id: int,
        session_id: str,
        message_id: int,
    ) -> TopicStatus:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicStatus).where(
                    TopicStatus.chat_id == chat_id,
                    TopicStatus.thread_id == thread_id,
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = TopicStatus(
                    chat_id=chat_id,
                    thread_id=thread_id,
                    session_id=session_id,
                    message_id=message_id,
                )
                session.add(record)
            else:
                record.session_id = session_id
                record.message_id = message_id
            await session.commit()
            await session.refresh(record)
            return record

    async def get_status_by_session(self, session_id: str) -> Optional[TopicStatus]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicStatus).where(TopicStatus.session_id == session_id)
            )
            return result.scalar_one_or_none()

    async def clear_status(self, session_id: str) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicStatus).where(TopicStatus.session_id == session_id)
            )
            record = result.scalar_one_or_none()
            if record is not None:
                await session.delete(record)
                await session.commit()

    async def get_state(self, chat_id: int, thread_id: int) -> Optional[TopicState]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicState).where(
                    TopicState.chat_id == chat_id,
                    TopicState.thread_id == thread_id,
                )
            )
            return result.scalar_one_or_none()

    async def set_state(
        self, chat_id: int, thread_id: int, state: str, data: dict
    ) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicState).where(
                    TopicState.chat_id == chat_id,
                    TopicState.thread_id == thread_id,
                )
            )
            record = result.scalar_one_or_none()
            if record:
                record.state = state
                record.data = data
            else:
                session.add(
                    TopicState(
                        chat_id=chat_id,
                        thread_id=thread_id,
                        state=state,
                        data=data,
                    )
                )
            await session.commit()

    async def clear_state(self, chat_id: int, thread_id: int) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(TopicState).where(
                    TopicState.chat_id == chat_id,
                    TopicState.thread_id == thread_id,
                )
            )
            record = result.scalar_one_or_none()
            if record:
                await session.delete(record)
                await session.commit()
