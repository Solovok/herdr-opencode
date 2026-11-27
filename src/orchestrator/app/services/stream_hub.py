"""Fan-out of OpenCode SSE events to session subscribers.

One upstream connection per machine is shared by every Telegram topic on that
machine.  The hub normalizes OpenCode's event names into a small stream
contract consumed by the gateway:

- ``text.started`` / ``text.delta`` / ``text.ended``
- ``done`` with the full assistant text and finish status

Tool events are intentionally not forwarded yet.
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Optional

from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.core import Machine
from app.services.runtime_service import RuntimeService

logger = get_logger(__name__)

STREAM_READ_TIMEOUT = 15.0
RECONNECT_MIN_SECONDS = 2.0
RECONNECT_MAX_SECONDS = 30.0
QUEUE_SIZE = 500


class StreamHub:
    """One OpenCode event stream per machine, many session subscribers."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._subscribers: dict[str, set[asyncio.Queue]] = {}
        self._state: dict[str, dict[str, Any]] = {}
        self._stopping = False

    async def start(self) -> None:
        self._stopping = False
        try:
            db = SessionLocal()
            try:
                machine_ids = [
                    row[0]
                    for row in db.query(Machine.id)
                    .filter(
                        Machine.runtime_api_url.isnot(None),
                        Machine.runtime_credential_key.isnot(None),
                    )
                    .all()
                ]
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001 - startup must not depend on DB
            logger.warning("stream_hub_machines_unavailable", error=str(exc))
            return
        for machine_id in machine_ids:
            self._ensure_task(machine_id)
        if machine_ids:
            logger.info("stream_hub_started", machines=machine_ids)

    async def stop(self) -> None:
        self._stopping = True
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._subscribers.clear()
        self._state.clear()
        logger.info("stream_hub_stopped")

    def _ensure_task(self, machine_id: str) -> None:
        task = self._tasks.get(machine_id)
        if task is None or task.done():
            self._tasks[machine_id] = asyncio.create_task(
                self._run_machine(machine_id)
            )

    async def _run_machine(self, machine_id: str) -> None:
        delay = RECONNECT_MIN_SECONDS
        while not self._stopping:
            adapter = None
            db = SessionLocal()
            try:
                adapter = RuntimeService(db).get_adapter(machine_id)
            except Exception as exc:  # noqa: BLE001 - machine may be offline
                logger.warning(
                    "stream_hub_adapter_unavailable",
                    machine_id=machine_id,
                    error=str(exc),
                )
                db.close()
                await asyncio.sleep(delay)
                delay = min(delay * 2, RECONNECT_MAX_SECONDS)
                continue
            finally:
                db.close()

            try:
                logger.info("stream_hub_connected", machine_id=machine_id)
                received = False
                async for event in adapter.stream_events():
                    received = True
                    await self._handle(machine_id, event)
                if received:
                    delay = RECONNECT_MIN_SECONDS
                logger.warning(
                    "stream_hub_stream_ended", machine_id=machine_id
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect forever
                logger.warning(
                    "stream_hub_stream_failed",
                    machine_id=machine_id,
                    error=str(exc),
                )
            finally:
                try:
                    await adapter.close()
                except Exception:  # noqa: BLE001
                    pass
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_SECONDS)

    async def subscribe(
        self,
        machine_id: str,
        session_id: str,
        runtime_session_id: Optional[str] = None,
    ) -> AsyncIterator[Optional[dict[str, Any]]]:
        """Yield normalized events; ``None`` is a keepalive tick.

        OpenCode events are keyed by the runtime session id (``ses_...``),
        while the public API uses the logical session id (``sess-...``).
        """
        self._ensure_task(machine_id)
        key = runtime_session_id or session_id
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.setdefault(key, set()).add(queue)
        try:
            while True:
                try:
                    event = await asyncio.wait_for(
                        queue.get(), timeout=STREAM_READ_TIMEOUT
                    )
                except asyncio.TimeoutError:
                    yield None
                    continue
                yield event
        finally:
            subscribers = self._subscribers.get(key)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(key, None)

    async def _publish(self, session_id: str, event: dict[str, Any]) -> None:
        subscribers = self._subscribers.get(session_id)
        if not subscribers:
            return
        for queue in list(subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass

    @staticmethod
    def _full_text(state: dict[str, Any]) -> str:
        texts = state.get("texts") or {}
        return "\n\n".join(
            texts[key] for key in sorted(texts) if texts[key]
        ).strip()

    async def _handle(self, machine_id: str, event: dict[str, Any]) -> None:
        event_type = event.get("type")
        data = event.get("data") or {}
        session_id = data.get("sessionID")
        if not session_id:
            return
        state = self._state.setdefault(
            session_id,
            {"message_id": None, "texts": {}, "tools": {}, "active": False},
        )

        if event_type == "session.execution.started":
            state["message_id"] = None
            state["texts"] = {}
            state["tools"] = {}
            state["active"] = True
            await self._publish(
                session_id,
                {
                    "type": "start",
                    "session_id": session_id,
                    "machine_id": machine_id,
                },
            )
            return

        if event_type == "session.tool.input.started":
            tool_id = data.get("id")
            name = data.get("name") or "tool"
            if tool_id:
                state["tools"][tool_id] = name
            state["active"] = True
            await self._publish(
                session_id,
                {
                    "type": "tool",
                    "session_id": session_id,
                    "tool_id": tool_id,
                    "name": name,
                    "state": "running",
                },
            )
            return

        if event_type in ("session.tool.progress",):
            tool_id = data.get("id")
            name = state["tools"].get(tool_id) or "tool"
            await self._publish(
                session_id,
                {
                    "type": "tool",
                    "session_id": session_id,
                    "tool_id": tool_id,
                    "name": name,
                    "state": "running",
                },
            )
            return

        if event_type in ("session.tool.success", "session.tool.failed"):
            tool_id = data.get("id")
            name = state["tools"].get(tool_id) or "tool"
            tool_state = "success" if event_type.endswith("success") else "failed"
            await self._publish(
                session_id,
                {
                    "type": "tool",
                    "session_id": session_id,
                    "tool_id": tool_id,
                    "name": name,
                    "state": tool_state,
                },
            )
            return

        if event_type == "session.text.started":
            message_id = data.get("assistantMessageID")
            if message_id != state.get("message_id"):
                state["message_id"] = message_id
                state["texts"] = {}
            state["active"] = True
            await self._publish(
                session_id,
                {
                    "type": "text.started",
                    "session_id": session_id,
                    "message_id": message_id,
                },
            )
            return

        if event_type == "session.text.delta":
            message_id = data.get("assistantMessageID")
            ordinal = int(data.get("ordinal") or 0)
            if message_id != state.get("message_id"):
                state["message_id"] = message_id
                state["texts"] = {}
            delta = data.get("delta") or ""
            if not delta:
                return
            state["active"] = True
            state["texts"][ordinal] = state["texts"].get(ordinal, "") + delta
            await self._publish(
                session_id,
                {
                    "type": "text.delta",
                    "session_id": session_id,
                    "message_id": message_id,
                    "ordinal": ordinal,
                    "delta": delta,
                    "text": self._full_text(state),
                },
            )
            return

        if event_type == "session.text.ended":
            message_id = data.get("assistantMessageID")
            ordinal = int(data.get("ordinal") or 0)
            if message_id != state.get("message_id"):
                state["message_id"] = message_id
                state["texts"] = {}
            state["texts"][ordinal] = data.get("text") or state["texts"].get(
                ordinal, ""
            )
            await self._publish(
                session_id,
                {
                    "type": "text.ended",
                    "session_id": session_id,
                    "message_id": message_id,
                    "ordinal": ordinal,
                    "text": self._full_text(state),
                },
            )
            return

        if event_type in (
            "session.execution.succeeded",
            "session.execution.failed",
            "session.execution.interrupted",
        ):
            status = event_type.rsplit(".", 1)[-1]
            state["active"] = False
            await self._publish(
                session_id,
                {
                    "type": "done",
                    "session_id": session_id,
                    "message_id": state.get("message_id"),
                    "text": self._full_text(state),
                    "status": status,
                    "error": data.get("error"),
                },
            )


stream_hub = StreamHub()
