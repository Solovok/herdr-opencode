"""Event poller for Orchestrator events.

Cursor and event IDs are persisted in SQLite so a gateway restart does not
replay old notifications. The cursor is inclusive (the orchestrator returns
events with ``timestamp >= cursor``), therefore deduplication by event_id is
mandatory.
"""

import asyncio
import re
from datetime import datetime, timedelta
from io import BytesIO
from typing import Optional

from sqlalchemy import delete, select
from telegram.ext import Application

from ..logging_setup import get_logger
from ..client import OrchestratorClient, OrchestratorAPIError
from ..db import Database
from ..db.models import EventCursor, ProcessedEvent, UserState
from ..config import Config
from ..streaming import DeliveredAnswer
from .sender import NotificationSender
from .interactive_store import InteractiveMessageStore
from .subscriptions import SubscriptionManager

logger = get_logger(__name__)

GLOBAL_CURSOR_KEY = "__global__"
DEDUP_RETENTION_DAYS = 7


def _human_text(text: str) -> str:
    """Drop tool-call markers while keeping real user/assistant text.

    OpenCode appends the final answer after tool parts in the same assistant
    message, so dropping the whole message when it only *starts* with
    ``[tool]`` would lose the answer.  Blank lines are preserved outside code
    fences because rich Markdown uses them to separate headings, lists,
    tables and code blocks.
    """
    lines: list[str] = []
    blank = False
    fence: Optional[str] = None
    for line in (text or "").splitlines():
        if fence is not None:
            lines.append(line)
            value = line.strip()
            if (
                value
                and value[0] == fence[0]
                and len(value) >= len(fence)
                and all(char == fence[0] for char in value)
            ):
                fence = None
            continue

        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            fence = match.group(1)
            blank = False
            lines.append(line)
            continue

        if line.strip().startswith("[tool]"):
            continue
        if not line.strip():
            if blank or not lines:
                continue
            blank = True
            lines.append("")
            continue
        blank = False
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines).strip()


class EventPoller:
    """Poll Orchestrator for events and send notifications."""

    def __init__(
        self,
        orchestrator: OrchestratorClient,
        bot_app: Application,
        db: Database,
        config: Config,
        forum_service=None,
        topic_store=None,
        stream_manager=None,
        voice_service=None,
    ):
        self.orchestrator = orchestrator
        self.bot_app = bot_app
        self.db = db
        self.config = config
        self.forum_service = forum_service
        self.topic_store = topic_store
        self.stream_manager = stream_manager
        self.voice_service = voice_service
        self.interactive_store = InteractiveMessageStore(db)
        self.notification_sender = NotificationSender(
            bot_app,
            db,
            throttle_seconds=config.notifications.throttle_seconds,
            topic_store=topic_store,
            interactive_store=self.interactive_store,
        )
        self.subscription_manager = SubscriptionManager(db)
        self._running = False
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if self._running:
            logger.warning("event_poller_already_running")
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("event_poller_started")

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("event_poller_stopped")

    async def _poll_loop(self) -> None:
        last_cursor, last_event_id = await self._load_cursor()
        if last_cursor is None:
            # First start: do not replay the entire event history. Fetch a
            # current snapshot so active sessions and pending permissions are
            # not silently lost.
            await self._send_snapshot()
            last_cursor = datetime.utcnow().isoformat()
            last_event_id = ""
            await self._save_cursor(last_cursor, "")
        else:
            try:
                cursor_time = datetime.fromisoformat(last_cursor.replace("Z", "+00:00"))
                age = datetime.now(cursor_time.tzinfo) - cursor_time
                if age > timedelta(hours=self.config.event_polling.max_cursor_age_hours):
                    logger.warning("event_cursor_stale", cursor=last_cursor, age_hours=age.total_seconds() / 3600)
                    await self._send_snapshot()
                    last_cursor = datetime.utcnow().isoformat()
                    await self._save_cursor(last_cursor, "")
            except (ValueError, TypeError):
                logger.warning("event_cursor_invalid", cursor=last_cursor)
                await self._send_snapshot()
                last_cursor = datetime.utcnow().isoformat()
                await self._save_cursor(last_cursor, "")

        while self._running:
            try:
                events, next_cursor = await self.orchestrator.get_events(
                    cursor=last_cursor,
                    limit=self.config.event_polling.batch_size,
                    cursor_event_id=last_event_id,
                )

                if events:
                    all_processed = True
                    for event in events:
                        event_id = event.get("event_id")
                        if not event_id:
                            continue
                        if await self._is_processed(event_id):
                            continue
                        try:
                            await self._process_event(event)
                        except Exception as exc:  # noqa: BLE001
                            all_processed = False
                            logger.error(
                                "event_processing_failed",
                                event_id=event_id,
                                event_type=event.get("event_type"),
                                error=str(exc),
                                exc_info=True,
                            )
                            break
                        await self._mark_processed(event_id, event.get("event_type", "unknown"))

                    if all_processed and next_cursor is not None:
                        last_cursor = next_cursor
                        last_event_id = events[-1].get("event_id", "")
                        await self._save_cursor(last_cursor, last_event_id)

                await asyncio.sleep(self.config.event_polling.interval_seconds)

            except OrchestratorAPIError as exc:
                logger.error(
                    "event_poll_api_error", error=str(exc), status_code=exc.status_code
                )
                await asyncio.sleep(30)
            except Exception as exc:  # noqa: BLE001
                logger.error("event_poll_error", error=str(exc), exc_info=True)
                await asyncio.sleep(30)

    # ------------------------------------------------------------------
    # Cursor and deduplication
    # ------------------------------------------------------------------

    async def _load_cursor(self) -> tuple[Optional[str], str]:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(EventCursor).where(EventCursor.session_id == GLOBAL_CURSOR_KEY)
            )
            cursor = result.scalar_one_or_none()
            return (cursor.cursor, cursor.last_event_id) if cursor else (None, "")

    async def _save_cursor(self, cursor: str, last_event_id: str) -> None:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(EventCursor).where(EventCursor.session_id == GLOBAL_CURSOR_KEY)
            )
            record = result.scalar_one_or_none()
            if record:
                record.cursor = cursor
                record.last_event_id = last_event_id
                record.updated_at = datetime.utcnow()
            else:
                session.add(
                    EventCursor(
                        session_id=GLOBAL_CURSOR_KEY,
                        cursor=cursor,
                        last_event_id=last_event_id,
                    )
                )
            await session.commit()

    async def _is_processed(self, event_id: str) -> bool:
        async with self.db.get_session() as session:
            result = await session.execute(
                select(ProcessedEvent.event_id).where(ProcessedEvent.event_id == event_id)
            )
            return result.scalar_one_or_none() is not None

    async def _mark_processed(self, event_id: str, event_type: str) -> None:
        async with self.db.get_session() as session:
            session.add(ProcessedEvent(event_id=event_id, event_type=event_type))
            cutoff = datetime.utcnow() - timedelta(days=DEDUP_RETENTION_DAYS)
            await session.execute(
                delete(ProcessedEvent).where(ProcessedEvent.processed_at < cutoff)
            )
            await session.commit()

    async def _send_snapshot(self) -> None:
        """Fetch and deliver the reconnect snapshot to subscribers."""
        try:
            snapshot = await self.orchestrator.get_snapshot()
        except OrchestratorAPIError as exc:
            logger.warning("snapshot_fetch_failed", error=str(exc))
            return

        subscribers = await self.subscription_manager.get_all_subscribers()
        if self.config.telegram.whitelist_chat_ids:
            allowed = set(self.config.telegram.whitelist_chat_ids)
            subscribers = [chat_id for chat_id in subscribers if chat_id in allowed]

        for chat_id in subscribers:
            try:
                await self.notification_sender.send_snapshot(chat_id, snapshot)
            except Exception as exc:  # noqa: BLE001
                logger.error("snapshot_send_failed", chat_id=chat_id, error=str(exc))

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    async def _process_event(self, event: dict) -> None:
        event_type = event.get("event_type", "")
        payload = event.get("payload") or {}
        session_id = event.get("logical_session_id") or payload.get("session_id")

        logger.debug("event_processing", type=event_type, event_id=event.get("event_id"))

        if event_type == "session.permission_requested":
            await self._handle_permission_requested(session_id, payload)
        elif event_type == "session.permission_resolved":
            await self._handle_permission_resolved(session_id, payload)
        elif event_type == "session.form_requested":
            await self._handle_form_requested(session_id, payload)
        elif event_type in ("session.form_replied", "session.form_resolved"):
            await self._handle_form_resolved(session_id, payload)
        elif event_type in (
            "session.budget_soft_threshold_reached",
            "session.budget_hard_threshold_reached",
        ):
            await self._handle_budget_alert(payload)
        elif event_type == "session.quota_exhausted":
            await self._handle_quota_exhausted(session_id, payload)
        elif event_type == "session.status_changed":
            await self._handle_status_changed(session_id, payload)
        elif event_type in ("session.lease_transferred", "session.runtime_transferred"):
            await self._handle_session_transferred(session_id, payload)
        elif event_type == "session.message_added":
            await self._handle_chat_message(session_id, payload)
        elif event_type == "session.file_ready":
            await self._handle_file_ready(session_id, payload)
        elif event_type == "session.pane_switched":
            await self._handle_pane_switched(payload)
        elif event_type == "session.pane_closed":
            await self._handle_pane_closed(payload)
        elif event_type == "session.archived":
            await self._handle_session_archived(session_id, payload)
        elif event_type == "session.restored":
            await self._handle_session_restored(session_id, payload)
        elif event_type == "session.deferred_restore_completed":
            await self._handle_deferred_restore_completed(session_id, payload)
        elif event_type == "session.deferred_restore_failed":
            await self._handle_deferred_restore_failed(session_id, payload)
        else:
            logger.debug("event_type_notified_not_required", type=event_type)

    async def _session_targets(
        self, session_id: str, notification_type: str
    ) -> list[tuple[int, int | None]]:
        if self.topic_store:
            record = await self.topic_store.get_by_session(session_id)
            if record and record.state == "active":
                return [(record.chat_id, record.thread_id)]
            if record or await self.topic_store.is_suppressed(session_id):
                # Archived/detached sessions must not fall back into General.
                return []
        return [(chat_id, None) for chat_id in await self._notify(notification_type)]

    async def _handle_chat_message(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        role = payload.get("role")
        if not session_id or role not in ("assistant", "user"):
            return
        # Telegram-originated user messages are already visible in the topic.
        if role == "user" and payload.get("request_id"):
            return
        text = _human_text(payload.get("text") or "")
        if not text:
            return
        if role == "user":
            text = "👤 " + text
            # User echoes are sent as plain MarkdownV2 and are not the rich
            # assistant path; keep them within one Telegram message.
            if len(text) > 3900:
                text = text[:3900] + "…"

        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        from telegram.error import BadRequest

        from ..menu import CallbackData
        from ..markdown import render_v2, to_plain
        from ..rich import send_rich_message

        if self.forum_service:
            record = (
                await self.topic_store.get_by_session(session_id)
                if self.topic_store
                else None
            )
            if record and record.state == "active":
                try:
                    if role == "assistant" and self.stream_manager:
                        runtime_id = payload.get("runtime_message_id")
                        delivered = self.stream_manager.was_delivered(
                            session_id, runtime_id
                        )
                        if not delivered:
                            delivered = await self.stream_manager.wait_for_delivery(
                                session_id,
                                runtime_id,
                                self.config.streaming.delivery_wait_seconds,
                            )
                        if delivered:
                            await self.forum_service.finish_working(session_id)
                            await self._send_answer_notice(session_id, runtime_id)
                            await self._attach_voice_reply(session_id, text)
                            return
                        if self.stream_manager.is_active(session_id):
                            await self.stream_manager.abort(session_id)
                    if role == "assistant":
                        await self.forum_service.send_rich(session_id, text)
                    else:
                        await self.forum_service.send(session_id, text)
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "forum_chat_send_failed",
                        session_id=session_id,
                        error=str(exc),
                    )
                if role == "assistant":
                    await self.forum_service.finish_working(session_id)
                    await self._attach_voice_reply(session_id, text)
                return

        async with self.db.get_session() as db:
            result = await db.execute(
                select(UserState).where(UserState.state == "chat_mode")
            )
            states = result.scalars().all()

        for state in states:
            data = state.data or {}
            if data.get("session_id") != session_id:
                continue
            chat_id = data.get("chat_id") or state.user_id
            keyboard = InlineKeyboardMarkup(
                [[
                    InlineKeyboardButton(
                        "🚪 Выйти из чата",
                        callback_data=CallbackData.encode("chat", "exit"),
                    )
                ]]
            )
            try:
                if role == "assistant" and self.stream_manager:
                    runtime_id = payload.get("runtime_message_id")
                    delivered = self.stream_manager.was_delivered(
                        session_id, runtime_id
                    )
                    if not delivered:
                        delivered = await self.stream_manager.wait_for_delivery(
                            session_id,
                            runtime_id,
                            self.config.streaming.delivery_wait_seconds,
                        )
                    if delivered:
                        return
                    if self.stream_manager.is_active(session_id):
                        await self.stream_manager.abort(session_id)
                if role == "assistant":
                    await send_rich_message(
                        self.bot_app.bot,
                        chat_id=chat_id,
                        text=text,
                        reply_markup=keyboard,
                    )
                else:
                    await self.bot_app.bot.send_message(
                        chat_id=chat_id,
                        text=render_v2(text),
                        parse_mode="MarkdownV2",
                        reply_markup=keyboard,
                    )
            except BadRequest:
                await self.bot_app.bot.send_message(
                    chat_id=chat_id,
                    text=to_plain(text),
                    reply_markup=keyboard,
                )
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "chat_message_send_failed",
                    chat_id=chat_id,
                    session_id=session_id,
                    error=str(exc),
                )

    async def _attach_voice_reply(
        self, session_id: str, text: str
    ) -> None:
        """Give the watch the first answer to its voice message."""
        if self.voice_service is None or not (text or "").strip():
            return
        try:
            await self.voice_service.attach_reply(session_id, text)
        except Exception as exc:  # noqa: BLE001 - reply capture is best effort
            logger.warning(
                "voice_reply_attach_failed",
                session_id=session_id,
                error=str(exc),
            )

    async def _send_answer_notice(
        self, session_id: str, runtime_id: Optional[str]
    ) -> None:
        """Bump the topic with a link when streaming edited an old message.

        Streaming keeps one message per turn, so a long turn leaves the answer
        above later notifications and Telegram does not move the topic.  A
        short notice with a direct link makes the answer discoverable.
        """
        if not self.forum_service or not self.stream_manager:
            return
        streaming_config = getattr(self.config, "streaming", None)
        threshold = getattr(streaming_config, "final_notice_seconds", 0)
        if not threshold:
            return
        getter = getattr(self.stream_manager, "delivery_info", None)
        if not callable(getter):
            return
        info = getter(session_id, runtime_id)
        if not isinstance(info, DeliveredAnswer) or not info.message_id:
            return
        if info.age_seconds < threshold:
            return
        try:
            await self.forum_service.send_answer_link(
                session_id, info.message_id
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "answer_notice_failed", session_id=session_id, error=str(exc)
            )

    async def _handle_file_ready(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        """Send a file the agent produced to the session topic."""
        if not session_id:
            return
        token = payload.get("token")
        if not token:
            logger.warning("file_ready_without_token", session_id=session_id)
            return
        name = payload.get("name") or "file"
        caption = (payload.get("caption") or "").strip() or f"📎 {name}"
        try:
            data = await self.orchestrator.download_file(token)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "file_fetch_failed",
                session_id=session_id,
                name=name,
                error=str(exc),
            )
            return

        for chat_id, thread_id in await self._session_targets(
            session_id, "session_completed"
        ):
            try:
                await self.bot_app.bot.send_document(
                    chat_id=chat_id,
                    document=BytesIO(data),
                    filename=name,
                    caption=caption[:1024],
                    message_thread_id=thread_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "file_send_failed",
                    session_id=session_id,
                    chat_id=chat_id,
                    name=name,
                    error=str(exc),
                )

    async def _notify(
        self, notification_type: str, session_id: Optional[str] = None
    ) -> list[int]:
        subscribers = await self.subscription_manager.get_subscribers(notification_type)
        if self.config.telegram.whitelist_chat_ids:
            allowed = set(self.config.telegram.whitelist_chat_ids)
            subscribers = [chat_id for chat_id in subscribers if chat_id in allowed]
        return subscribers

    async def _handle_permission_requested(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        for chat_id, thread_id in await self._session_targets(
            session_id, "session_waiting"
        ):
            await self.notification_sender.send_permission_request(
                chat_id=chat_id,
                session=session,
                permission_id=payload.get("permission_id", ""),
                action=payload.get("action"),
                resources=payload.get("resources") or [],
                expires_in=payload.get("expires_in_seconds"),
                metadata=payload.get("metadata"),
                thread_id=thread_id,
            )
        if self.forum_service:
            await self.forum_service.finish_working(session_id)

    async def _handle_form_requested(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        for chat_id, thread_id in await self._session_targets(
            session_id, "session_waiting"
        ):
            await self.notification_sender.send_form_request(
                chat_id=chat_id, session=session, form=payload, thread_id=thread_id
            )
        if self.forum_service:
            await self.forum_service.finish_working(session_id)

    async def _handle_permission_resolved(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        permission_id = payload.get("permission_id")
        if not permission_id:
            return
        approved = payload.get("approved")
        reason = payload.get("reason")
        if reason == "timeout":
            title = "⏱ Срок разрешения истёк"
        elif approved is True:
            title = "✅ Разрешено"
        elif approved is False:
            title = "❌ Отклонено"
        else:
            title = "✅ Разрешение обработано"
        text = (
            f"{title}\n\n"
            f"ID запроса: {permission_id}\n"
            "Запрос больше не ожидает ответа."
        )
        await self._resolve_interactive("permission", permission_id, text)

    async def _handle_form_resolved(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        form_id = payload.get("form_id") or payload.get("id")
        if not form_id:
            return
        text = (
            "✅ Вопрос снят\n\n"
            f"ID: {form_id}\n"
            "Ответ больше не требуется."
        )
        await self._resolve_interactive("form", form_id, text)

    async def _resolve_interactive(
        self, kind: str, entity_id: str, text: str
    ) -> None:
        from telegram import InlineKeyboardMarkup
        from telegram.error import BadRequest

        records = await self.interactive_store.list_pending(kind, entity_id)
        for record in records:
            if kind == "form" and self.topic_store and record.thread_id:
                try:
                    await self.topic_store.clear_state(
                        record.chat_id, record.thread_id
                    )
                except Exception:  # noqa: BLE001
                    pass
            try:
                await self.bot_app.bot.edit_message_text(
                    chat_id=record.chat_id,
                    message_id=record.message_id,
                    text=text,
                    reply_markup=InlineKeyboardMarkup([]),
                )
            except BadRequest:
                # Already edited by a Telegram callback or deleted.
                pass
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "interactive_message_resolve_failed",
                    kind=kind,
                    entity_id=entity_id,
                    message_id=record.message_id,
                    error=str(exc),
                )
        await self.interactive_store.mark_resolved(kind, entity_id)

    async def _handle_budget_alert(self, payload: dict) -> None:
        for chat_id in await self._notify("budget_alert"):
            await self.notification_sender.send_budget_threshold(
                chat_id=chat_id, payload=payload
            )

    async def _handle_quota_exhausted(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        for chat_id, thread_id in await self._session_targets(
            session_id, "quota_exhausted"
        ):
            await self.notification_sender.send_quota_exhausted(
                chat_id=chat_id,
                session=session,
                account_id=payload.get("account_id") or "неизвестно",
                thread_id=thread_id,
            )
        if self.forum_service:
            await self.forum_service.finish_working(session_id)

    async def _handle_pane_switched(self, payload: dict) -> None:
        """Follow the OpenCode session that is actually shown in a Herdr pane."""
        new_session_id = payload.get("new_session_id")
        if not new_session_id or not self.forum_service or not self.topic_store:
            return
        old_session_id = payload.get("old_session_id")
        try:
            record = await self.forum_service.rebind(
                old_session_id=old_session_id,
                new_session_id=new_session_id,
                project_id=payload.get("project_id"),
                machine_id=payload.get("machine_id"),
                pane_id=payload.get("pane_id"),
                session_title=payload.get("session_title"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "pane_switch_rebind_failed",
                old_session_id=old_session_id,
                new_session_id=new_session_id,
                error=str(exc),
                exc_info=True,
            )
            return
        if record is None:
            logger.debug(
                "pane_switch_no_topic",
                old_session_id=old_session_id,
                new_session_id=new_session_id,
            )

    async def _handle_pane_closed(self, payload: dict) -> None:
        """Tell the topic that its pane is gone and offer next actions."""
        session_id = payload.get("session_id")
        if not session_id or not self.forum_service or not self.topic_store:
            return

        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        # A transfer or session switch closes the old pane on purpose.  The
        # new pane is already recorded; do not ask the user to "reopen" it.
        old_machine = payload.get("machine_id")
        old_pane = payload.get("pane_id")
        moved = bool(
            old_machine and session.owner_machine_id != old_machine
        )
        pane_changed = bool(
            old_pane
            and session.herdr_pane_id
            and session.herdr_pane_id != old_pane
        )
        if session.archived_at is None and (moved or pane_changed):
            await self.topic_store.update_pane(session_id, session.herdr_pane_id)
            logger.debug(
                "pane_closed_expected",
                session_id=session_id,
                old_pane=old_pane,
                old_machine=old_machine,
                new_pane=session.herdr_pane_id,
                new_machine=session.owner_machine_id,
            )
            return
        if session.archived_at is not None:
            return

        await self.topic_store.update_pane(session_id, None)

        from telegram import InlineKeyboardButton, InlineKeyboardMarkup

        from ..menu import CallbackData

        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🖥 Открыть",
                        callback_data=CallbackData.encode("tpanel", "open"),
                    ),
                    InlineKeyboardButton(
                        "🗑 В архив",
                        callback_data=CallbackData.encode("tpanel", "archive"),
                    ),
                ]
            ]
        )
        try:
            await self.forum_service.send(
                session_id,
                "🖥 *Панель Herdr закрыта*\n\n"
                "Сессия остаётся активной. Открыть панель заново "
                "или отправить сессию в архив?",
                reply_markup=keyboard,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "pane_closed_notice_failed",
                session_id=session_id,
                error=str(exc),
            )

    async def _handle_session_archived(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        """Delete the topic when a session is archived from any surface."""
        if not session_id or not self.forum_service or not self.topic_store:
            return
        try:
            record = await self.topic_store.get_by_session(session_id)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "archived_topic_lookup_failed",
                session_id=session_id,
                error=str(exc),
            )
            return
        if not record or record.state != "active":
            return
        try:
            await self.forum_service.archive(session_id)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "archived_topic_delete_failed",
                session_id=session_id,
                error=str(exc),
                exc_info=True,
            )

    async def _handle_status_changed(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id:
            return
        new_status = payload.get("new_status")
        if new_status not in ("completed", "failed", "cancelled"):
            return

        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        if new_status == "failed":
            for chat_id, thread_id in await self._session_targets(
                session_id, "session_failed"
            ):
                await self.notification_sender.send_session_failed(
                    chat_id=chat_id,
                    session=session,
                    error=payload.get("error")
                    or "Среда выполнения сообщила об ошибке",
                    thread_id=thread_id,
                )
        elif new_status == "completed":
            for chat_id, thread_id in await self._session_targets(
                session_id, "session_completed"
            ):
                await self.notification_sender.send_session_completed(
                    chat_id=chat_id, session=session, thread_id=thread_id
                )
        if self.forum_service:
            await self.forum_service.finish_working(session_id)

    async def _handle_session_transferred(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        record = (
            await self.topic_store.get_by_session(session_id)
            if self.topic_store
            else None
        )
        if record is not None and record.state == "active":
            # The topic itself is the notification.  Keep its pane and
            # auto-generated title in sync, but do not add a chat message:
            # after a transfer the session is already visible in the topic.
            if session.herdr_pane_id:
                await self.topic_store.update_pane(
                    session_id, session.herdr_pane_id
                )
            suffix = session_id[-6:]
            if suffix and suffix in record.title:
                title = (
                    f"{session.project_id} · {session.owner_machine_id} · "
                    f"{suffix}"
                )
                if title != record.title:
                    try:
                        await self.forum_service.rename(session_id, title)
                    except Exception as exc:  # noqa: BLE001
                        logger.error(
                            "transfer_topic_rename_failed",
                            session_id=session_id,
                            error=str(exc),
                        )
            if self.forum_service:
                await self.forum_service.finish_working(session_id)
            return

        for chat_id, thread_id in await self._session_targets(
            session_id, "session_transferred"
        ):
            await self.notification_sender.send_session_transferred(
                chat_id=chat_id,
                session=session,
                from_machine=payload.get("from_machine"),
                to_machine=payload.get("to_machine")
                or payload.get("target_machine_id"),
                thread_id=thread_id,
            )

    async def _session_topic_title(self, session) -> str:
        """Human title for a session topic: project · machine · id tail."""
        project_name = session.project_id
        try:
            project = await self.orchestrator.get_project(session.project_id)
            project_name = project.name
        except Exception:  # noqa: BLE001 - title is cosmetic
            pass
        return f"{project_name} · {session.owner_machine_id} · {session.id[-6:]}"

    async def _handle_session_restored(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        """A snapshot restore reuses the session, so its topic must live again.

        Without this the restored session has no active topic and every
        message and notification is silently dropped (by design, so archived
        sessions never leak into General).
        """
        if not session_id or not self.forum_service:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        intro = "🪟 Сессия восстановлена из снапшота."
        record = (
            await self.topic_store.get_by_session(session_id)
            if self.topic_store
            else None
        )
        if record is not None and record.state == "active":
            try:
                await self.forum_service.send(session_id, intro)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "restored_topic_notice_failed",
                    session_id=session_id,
                    error=str(exc),
                )
            return

        if self.topic_store and await self.topic_store.is_suppressed(session_id):
            # Another session took over this pane; do not resurrect the topic.
            return

        try:
            if record is None:
                await self.forum_service.create(
                    session_id=session_id,
                    title=await self._session_topic_title(session),
                    project_id=session.project_id,
                    machine_id=session.owner_machine_id,
                    pane_id=session.herdr_pane_id,
                    intro_text=intro,
                )
            else:
                reopened = await self.topic_store.reopen(session_id)
                if reopened is None:
                    return
                await self.forum_service.send(session_id, intro)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "restored_topic_failed", session_id=session_id, error=str(exc)
            )

    async def _handle_deferred_restore_completed(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        if not session_id or not self.forum_service:
            return
        try:
            session = await self.orchestrator.get_session(session_id)
        except OrchestratorAPIError:
            logger.error("session_not_found", session_id=session_id)
            return

        record = (
            await self.topic_store.get_by_session(session_id)
            if self.topic_store
            else None
        )
        if not record or record.state != "active":
            try:
                record = await self.forum_service.create(
                    session_id=session_id,
                    title=await self._session_topic_title(session),
                    project_id=session.project_id,
                    machine_id=session.owner_machine_id,
                    pane_id=session.herdr_pane_id,
                    intro_text="🪟 Сессия восстановлена из отложенного переноса.",
                )
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "deferred_restore_topic_failed",
                    session_id=session_id,
                    error=str(exc),
                )
                return

        from ..menu import CallbackData, MenuBuilder

        builder = MenuBuilder()
        builder.add_button(
            "💬 Войти в чат",
            CallbackData.encode("session", "chat", session_id),
            "",
        )
        builder.add_button(
            "📋 Детали",
            CallbackData.encode("session", "details", session_id),
            "",
        )
        await self.forum_service.send(
            session_id,
            "✅ Сессия восстановлена на "
            f"`{session.owner_machine_id}` из отложенного переноса.\n"
            f"Поколение: {session.generation}\n"
            f"Панель: `{session.herdr_pane_id or '—'}`",
            reply_markup=builder.build(),
        )

    async def _handle_deferred_restore_failed(
        self, session_id: Optional[str], payload: dict
    ) -> None:
        error = payload.get("error") or "неизвестная ошибка"
        target = payload.get("target_machine_id") or "целевая машина"
        text = (
            "⚠️ Не удалось автоматически восстановить сессию "
            f"`{session_id}` на `{target}`.\n\n"
            f"Причина: {error}\n\n"
            "Исправьте причину (git, модель, доступность машины) и "
            "повторите восстановление из истории."
        )
        for user_id in self.config.telegram.whitelist_user_ids:
            try:
                await self.bot_app.bot.send_message(chat_id=user_id, text=text)
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "deferred_restore_alert_failed",
                    chat_id=user_id,
                    error=str(exc),
                )
