"""Live assistant-response streaming into Telegram forum topics."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select

from .client import OrchestratorClient
from .config import StreamingConfig
from .db import Database
from .db.models import UserState
from .logging_setup import get_logger
from .rich import (
    MAX_RICH_CHARS,
    edit_rich_message,
    result_message_id,
    send_rich_message,
    stabilize_partial_markdown,
)
from .topics.store import TopicStore

logger = get_logger(__name__)

DELIVERY_TTL_SECONDS = 600.0
STREAM_INITIAL_CHARS = 3_500


@dataclass
class StreamState:
    session_id: str
    chat_id: int
    thread_id: Optional[int]
    message_id: Optional[int] = None
    message_started_at: Optional[float] = None
    runtime_message_id: Optional[str] = None
    text: str = ""
    status: str = ""
    last_sent_text: str = ""
    active: bool = False
    aborted: bool = False
    private: bool = False
    draft_id: Optional[int] = None
    pump_task: Optional[asyncio.Task] = None
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class _Delivered:
    runtime_message_id: str
    at: float = field(default_factory=time.monotonic)
    message_id: Optional[int] = None
    age_seconds: float = 0.0


@dataclass(frozen=True)
class DeliveredAnswer:
    """A streamed answer that already sits in the chat."""

    message_id: int
    age_seconds: float


class StreamManager:
    """Maintain one SSE subscription per active session topic."""

    def __init__(
        self,
        orchestrator: OrchestratorClient,
        bot,
        topic_store: TopicStore,
        config: StreamingConfig,
        db: Optional[Database] = None,
    ):
        self.orchestrator = orchestrator
        self.bot = bot
        self.topic_store = topic_store
        self.config = config
        self.db = db
        self._states: dict[str, StreamState] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._delivered: dict[str, list[_Delivered]] = {}
        self._supervisor: Optional[asyncio.Task] = None
        self._stopping = False
        self._draft_seq = int(time.time()) % 2_000_000_000

    async def start(self) -> None:
        self._stopping = False
        self._supervisor = asyncio.create_task(self._supervise())
        logger.info("stream_manager_started")

    async def stop(self) -> None:
        self._stopping = True
        if self._supervisor:
            self._supervisor.cancel()
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()
        if self._supervisor:
            await asyncio.gather(self._supervisor, return_exceptions=True)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for state in list(self._states.values()):
            await self._abort_state(state)
        self._states.clear()
        logger.info("stream_manager_stopped")

    async def _supervise(self) -> None:
        while not self._stopping:
            try:
                wanted: dict[str, tuple[int, Optional[int], bool]] = {}
                records = await self.topic_store.list_active()
                for record in records:
                    wanted[record.session_id] = (
                        record.chat_id,
                        record.thread_id,
                        False,
                    )
                if self.db is not None:
                    async with self.db.get_session() as session:
                        result = await session.execute(
                            select(UserState).where(
                                UserState.state == "chat_mode"
                            )
                        )
                        for row in result.scalars().all():
                            data = row.data or {}
                            session_id = data.get("session_id")
                            if not session_id or session_id in wanted:
                                continue
                            chat_id = data.get("chat_id") or row.user_id
                            wanted[session_id] = (chat_id, None, True)

                for session_id, (chat_id, thread_id, private) in wanted.items():
                    await self._ensure(
                        session_id, chat_id, thread_id, private
                    )
                for session_id in list(self._tasks):
                    if session_id not in wanted:
                        await self._remove(session_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.error("stream_supervisor_failed", error=str(exc))
            await asyncio.sleep(self.config.active_refresh_seconds)

    async def _ensure(
        self,
        session_id: str,
        chat_id: int,
        thread_id: Optional[int],
        private: bool,
    ) -> None:
        state = self._states.get(session_id)
        if state is not None and (
            state.chat_id != chat_id
            or state.thread_id != thread_id
            or state.private != private
        ):
            await self._abort_state(state)
            self._states.pop(session_id, None)
            state = None
        if state is None:
            state = StreamState(
                session_id=session_id,
                chat_id=chat_id,
                thread_id=thread_id,
                private=private,
            )
            self._states[session_id] = state
        task = self._tasks.get(session_id)
        if task is None or task.done():
            self._tasks[session_id] = asyncio.create_task(
                self._run_session(session_id)
            )

    async def _remove(self, session_id: str) -> None:
        task = self._tasks.pop(session_id, None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        state = self._states.pop(session_id, None)
        if state:
            await self._abort_state(state)

    async def _run_session(self, session_id: str) -> None:
        delay = self.config.reconnect_seconds
        while not self._stopping:
            received = False
            try:
                async for event in self.orchestrator.stream_session(session_id):
                    received = True
                    await self._handle(session_id, event)
                logger.info("stream_session_ended", session_id=session_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "stream_session_failed",
                    session_id=session_id,
                    error=str(exc),
                )
                state = self._states.get(session_id)
                if state is not None:
                    # Do not leave a stale "working" message: the event
                    # poller will deliver the final answer as a fallback.
                    await self._abort_state(state)
            if received:
                delay = self.config.reconnect_seconds
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    async def _handle(self, session_id: str, event: dict[str, Any]) -> None:
        state = self._states.get(session_id)
        if state is None:
            return
        event_type = event.get("type")
        message_id = event.get("message_id")

        if event_type == "start":
            await self._finish_segment(state)
            state.runtime_message_id = None
            state.text = ""
            state.status = ""
            state.active = True
            state.aborted = False
            if state.private:
                state.draft_id = self._next_draft_id()
            return

        if event_type == "tool":
            state.active = True
            name = event.get("name") or "tool"
            tool_state = event.get("state")
            if tool_state == "running":
                state.status = f"🔧 {name}…"
            elif tool_state == "failed":
                state.status = f"⚠️ {name}"
            else:
                state.status = f"✅ {name}"
            self._ensure_pump(state)
            return

        if event_type == "text.started":
            await self._switch_message(state, message_id)
            state.status = ""
            state.active = True
            return

        if event_type in ("text.delta", "text.ended"):
            await self._switch_message(state, message_id)
            state.active = True
            text = event.get("text")
            if isinstance(text, str) and text:
                state.text = text
                state.status = ""
            if (state.text or state.status) and not state.aborted:
                self._ensure_pump(state)
            return

        if event_type == "done":
            await self._switch_message(state, message_id)
            await self._finalize(state, event)

    async def _switch_message(
        self, state: StreamState, message_id: Optional[str]
    ) -> None:
        if not message_id or message_id == state.runtime_message_id:
            return
        if state.message_id and state.text:
            await self._finish_segment(state)
        else:
            # Keep a status-only placeholder and turn it into the answer.
            state.text = ""
            state.status = ""
        state.runtime_message_id = message_id
        state.aborted = False
        if state.private:
            state.draft_id = self._next_draft_id()

    def _ensure_pump(self, state: StreamState) -> None:
        if state.pump_task is None or state.pump_task.done():
            state.stop_event = asyncio.Event()
            state.pump_task = asyncio.create_task(self._pump(state))

    def _display_text(self, state: StreamState) -> str:
        parts = [part for part in (state.status, state.text) if part]
        return "\n\n".join(parts)

    async def _pump(self, state: StreamState) -> None:
        while state.active and not state.aborted and not self._stopping:
            display = self._display_text(state)
            if not display:
                await self._sleep_or_stop(state, 0.2)
                continue
            if state.private:
                if display != state.last_sent_text:
                    await self._send_draft(state)
                await self._sleep_or_stop(
                    state, max(0.0, self.config.edit_interval_seconds)
                )
                continue
            if state.message_id is None:
                await self._send_initial(state)
                continue
            if display == state.last_sent_text:
                await self._sleep_or_stop(state, 0.2)
                continue
            await self._edit(state)
            await self._sleep_or_stop(
                state, max(0.0, self.config.edit_interval_seconds)
            )

    async def _sleep_or_stop(self, state: StreamState, delay: float) -> None:
        if state.stop_event.is_set():
            return
        try:
            await asyncio.wait_for(state.stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass

    async def _send_draft(self, state: StreamState) -> None:
        if state.aborted or not state.private:
            return
        if not state.draft_id:
            state.draft_id = self._next_draft_id()
        display = self._display_text(state)
        if not display:
            return
        try:
            await self.bot.do_api_request(
                "sendRichMessageDraft",
                {
                    "chat_id": state.chat_id,
                    "draft_id": state.draft_id,
                    "rich_message": {
                        "markdown": stabilize_partial_markdown(display)
                    },
                },
            )
            state.last_sent_text = display
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "stream_draft_failed",
                session_id=state.session_id,
                error=str(exc),
            )
            await self._abort_state(state)

    def _next_draft_id(self) -> int:
        self._draft_seq = (self._draft_seq + 1) % 2_000_000_000
        return self._draft_seq or 1

    async def _send_initial(self, state: StreamState) -> None:
        display = self._display_text(state)
        if not display:
            return
        text = stabilize_partial_markdown(display)[:STREAM_INITIAL_CHARS]
        try:
            results = await send_rich_message(
                self.bot,
                chat_id=state.chat_id,
                thread_id=state.thread_id,
                text=text,
                disable_notification=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "stream_initial_failed",
                session_id=state.session_id,
                error=str(exc),
            )
            state.aborted = True
            return
        ids = [result_message_id(result) for result in results]
        ids = [value for value in ids if value]
        if not ids:
            state.aborted = True
            return
        state.message_id = ids[-1]
        state.message_started_at = time.monotonic()
        state.last_sent_text = display

    async def _edit(self, state: StreamState) -> None:
        display = self._display_text(state)
        if state.aborted or not state.message_id or not display:
            return
        try:
            await edit_rich_message(
                self.bot,
                chat_id=state.chat_id,
                message_id=state.message_id,
                text=display,
                max_fallback_chars=3_900,
            )
            state.last_sent_text = display
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "stream_edit_failed",
                session_id=state.session_id,
                error=str(exc),
            )
            await self._abort_state(state)

    async def _finish_segment(self, state: StreamState) -> None:
        """Finalize the current assistant message before a new one starts."""
        await self._stop_pump(state)
        if state.text and not state.aborted and (state.private or state.message_id):
            delivered = await self._deliver_text(state, state.text)
            if delivered and state.runtime_message_id:
                self._mark_delivered(
                    state.session_id,
                    state.runtime_message_id,
                    message_id=state.message_id,
                    age_seconds=self._message_age(state),
                )
        elif state.message_id and state.aborted:
            await self._delete_partial(state)
        state.message_id = None
        state.message_started_at = None
        state.text = ""
        state.status = ""
        state.last_sent_text = ""
        state.draft_id = None
        state.active = False
        state.aborted = False

    async def _finalize(self, state: StreamState, event: dict[str, Any]) -> None:
        await self._stop_pump(state)
        if state.aborted:
            await self._delete_partial(state)
            state.active = False
            state.draft_id = None
            return
        text = event.get("text")
        if not isinstance(text, str):
            text = state.text
        runtime_id = event.get("message_id") or state.runtime_message_id
        status = event.get("status")

        if status == "failed" and not text:
            await self._delete_partial(state)
            state.active = False
            state.text = ""
            state.status = ""
            state.draft_id = None
            return
        if not text:
            await self._delete_partial(state)
            state.active = False
            state.text = ""
            state.status = ""
            state.draft_id = None
            return
        if state.message_id is None and not state.private:
            # The stream started after the deltas or never displayed a
            # partial.  Let the event poller send the final answer once.
            state.active = False
            state.text = ""
            state.status = ""
            state.draft_id = None
            return

        delivered = await self._deliver_text(state, text)
        if delivered and runtime_id:
            self._mark_delivered(
                state.session_id,
                runtime_id,
                message_id=state.message_id,
                age_seconds=self._message_age(state),
            )
        state.message_id = None
        state.message_started_at = None
        state.text = ""
        state.status = ""
        state.last_sent_text = ""
        state.draft_id = None
        state.active = False

    async def _deliver_text(self, state: StreamState, text: str) -> bool:
        if state.private:
            try:
                results = await send_rich_message(
                    self.bot,
                    chat_id=state.chat_id,
                    text=text,
                )
                return any(result_message_id(result) for result in results)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "stream_private_final_failed",
                    session_id=state.session_id,
                    error=str(exc),
                )
                return False
        if not state.message_id:
            return False
        if len(text) <= MAX_RICH_CHARS:
            try:
                await edit_rich_message(
                    self.bot,
                    chat_id=state.chat_id,
                    message_id=state.message_id,
                    text=text,
                )
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "stream_final_edit_failed",
                    session_id=state.session_id,
                    error=str(exc),
                )
                await self._delete_partial(state)
                return False

        await self._delete_partial(state)
        try:
            results = await send_rich_message(
                self.bot,
                chat_id=state.chat_id,
                thread_id=state.thread_id,
                text=text,
            )
            return any(result_message_id(result) for result in results)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "stream_final_send_failed",
                session_id=state.session_id,
                error=str(exc),
            )
            return False

    async def _stop_pump(self, state: StreamState) -> None:
        state.active = False
        state.stop_event.set()
        task = state.pump_task
        state.pump_task = None
        if task and task is not asyncio.current_task():
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _abort_state(self, state: StreamState) -> None:
        await self._stop_pump(state)
        await self._delete_partial(state)
        state.active = False
        state.aborted = True
        state.text = ""
        state.status = ""
        state.last_sent_text = ""
        state.draft_id = None

    async def _delete_partial(self, state: StreamState) -> None:
        message_id = state.message_id
        state.message_id = None
        state.message_started_at = None
        if not message_id:
            return
        try:
            await self.bot.delete_message(state.chat_id, message_id)
        except Exception:  # noqa: BLE001 - already deleted / not found
            pass

    @staticmethod
    def _message_age(state: StreamState) -> float:
        if state.message_started_at is None:
            return 0.0
        return max(0.0, time.monotonic() - state.message_started_at)

    def _mark_delivered(
        self,
        session_id: str,
        runtime_message_id: str,
        *,
        message_id: Optional[int] = None,
        age_seconds: float = 0.0,
    ) -> None:
        self._delivered.setdefault(session_id, []).append(
            _Delivered(
                runtime_message_id=runtime_message_id,
                message_id=message_id,
                age_seconds=age_seconds,
            )
        )
        self._prune_delivered(session_id)

    def delivery_info(
        self, session_id: str, runtime_message_id: Optional[str]
    ) -> Optional[DeliveredAnswer]:
        """Where a streamed answer landed, if it is still tracked."""
        if not runtime_message_id:
            return None
        self._prune_delivered(session_id)
        for item in self._delivered.get(session_id, []):
            if item.runtime_message_id != runtime_message_id:
                continue
            if item.message_id is None:
                return None
            return DeliveredAnswer(
                message_id=item.message_id,
                age_seconds=item.age_seconds,
            )
        return None

    def _prune_delivered(self, session_id: str) -> None:
        cutoff = time.monotonic() - DELIVERY_TTL_SECONDS
        values = [
            item
            for item in self._delivered.get(session_id, [])
            if item.at >= cutoff
        ]
        if values:
            self._delivered[session_id] = values
        else:
            self._delivered.pop(session_id, None)

    def was_delivered(
        self, session_id: str, runtime_message_id: Optional[str]
    ) -> bool:
        if not runtime_message_id:
            return False
        self._prune_delivered(session_id)
        return any(
            item.runtime_message_id == runtime_message_id
            for item in self._delivered.get(session_id, [])
        )

    def is_active(self, session_id: str) -> bool:
        state = self._states.get(session_id)
        return bool(state and state.active)

    async def abort(self, session_id: str) -> None:
        """Stop streaming a session; the poller will send the final answer."""
        state = self._states.get(session_id)
        if state is not None:
            await self._abort_state(state)

    async def wait_for_delivery(
        self,
        session_id: str,
        runtime_message_id: Optional[str],
        timeout: float,
    ) -> bool:
        if self.was_delivered(session_id, runtime_message_id):
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(0.1)
            if self.was_delivered(session_id, runtime_message_id):
                return True
            if not self.is_active(session_id):
                return False
        return False
