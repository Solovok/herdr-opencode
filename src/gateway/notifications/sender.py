"""Notification sender for Telegram Gateway."""

import asyncio
from datetime import datetime, timedelta
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application
from sqlalchemy import text

from ..logging_setup import get_logger
from ..db import Database
from ..menu import (
    MenuBuilder,
    CallbackData,
    status_icon,
    format_money,
    create_permission_card,
    create_form_card,
    create_form_field_card,
    field_accepts_text,
    permission_action_label,
    truncate,
)
from ..markdown import render_v2, to_plain
from telegram.error import BadRequest, RetryAfter
from ..client.models import SessionResponse, BudgetResponse
from .interactive_store import InteractiveMessageStore

logger = get_logger(__name__)


def _session_detail_keyboard(
    session_id: str, thread_id: Optional[int] = None
) -> InlineKeyboardMarkup:
    """Session details buttons, scoped to a topic when one is available."""
    builder = MenuBuilder()
    if thread_id is not None:
        builder.add_button("Детали", CallbackData.encode("tpanel", "info"), "📋")
        builder.add_button(
            "Сообщения", CallbackData.encode("tpanel", "messages"), "💬"
        )
    else:
        builder.add_button(
            "Детали", CallbackData.encode("session", "details", session_id), "📋"
        )
        builder.add_button(
            "Сообщения", CallbackData.encode("session", "messages", session_id), "💬"
        )
    builder.add_button("Закрыть", "noop", "✅")
    return builder.build()


class NotificationSender:
    """Send notifications to subscribed users."""

    def __init__(
        self,
        bot_app: Application,
        db: Database,
        throttle_seconds: int = 300,
        topic_store=None,
        interactive_store: Optional[InteractiveMessageStore] = None,
    ):
        """Initialize sender.

        Args:
            bot_app: Telegram bot application
            db: Database instance
            throttle_seconds: Throttle window (default 5 min)
            topic_store: Optional TopicStore for multi-field form state
            interactive_store: Optional store for permission/form message ids
        """
        self.bot_app = bot_app
        self.db = db
        self.throttle_seconds = throttle_seconds
        self.topic_store = topic_store
        self.interactive_store = interactive_store or InteractiveMessageStore(db)

    async def _is_throttled(
        self,
        chat_id: int,
        notification_type: str,
        entity_id: str,
    ) -> bool:
        """Check if notification is throttled.

        Args:
            chat_id: Telegram chat ID
            notification_type: Notification type
            entity_id: Entity ID (session_id, budget_id, etc.)

        Returns:
            True if throttled
        """
        async with self.db.get_session() as session:
            # Check last notification of this type for this entity
            result = await session.execute(
                text("""
                SELECT sent_at FROM notification_throttles
                WHERE chat_id = :chat_id AND notification_type = :notification_type AND entity_id = :entity_id
                ORDER BY sent_at DESC LIMIT 1
                """),
                {"chat_id": chat_id, "notification_type": notification_type, "entity_id": entity_id},
            )
            row = result.fetchone()

            if row:
                last_sent = datetime.fromisoformat(row[0])
                if datetime.now() - last_sent < timedelta(seconds=self.throttle_seconds):
                    return True

            # Record this notification
            await session.execute(
                text("""
                INSERT INTO notification_throttles (chat_id, notification_type, entity_id, sent_at)
                VALUES (:chat_id, :notification_type, :entity_id, :sent_at)
                """),
                {"chat_id": chat_id, "notification_type": notification_type, "entity_id": entity_id, "sent_at": datetime.now().isoformat()},
            )
            await session.commit()

            return False

    async def _send(
        self, chat_id: int, text: str, reply_markup=None, thread_id: int | None = None
    ):
        """Send a MarkdownV2 message, falling back to plain text."""
        import asyncio

        kwargs = {"chat_id": chat_id, "reply_markup": reply_markup}
        if thread_id is not None:
            kwargs["message_thread_id"] = thread_id
        try:
            return await self.bot_app.bot.send_message(
                **kwargs,
                text=render_v2(text),
                parse_mode="MarkdownV2",
            )
        except RetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            return await self.bot_app.bot.send_message(
                **kwargs,
                text=render_v2(text),
                parse_mode="MarkdownV2",
            )
        except BadRequest as exc:
            message = str(exc).lower()
            if "parse entities" not in message and "can't find end" not in message:
                raise
            return await self.bot_app.bot.send_message(
                **kwargs,
                text=to_plain(text),
            )

    async def send_budget_threshold(self, chat_id: int, payload: dict) -> None:
        """Send a budget threshold notification from an event payload."""
        budget_id = payload.get("budget_id", "неизвестно")
        threshold = payload.get("threshold", "неизвестно")
        spent = payload.get("spent_amount")
        limit = payload.get("limit_amount")
        percent = payload.get("percent_used")
        name = payload.get("budget_name") or budget_id

        entity_id = f"budget_{budget_id}_{threshold}"
        if await self._is_throttled(chat_id, "budget_alert", entity_id):
            return

        icon = "🔴" if threshold == "hard" else "⚠️"
        severity = "КРИТИЧНО" if threshold == "hard" else "Предупреждение"
        money = f"{float(spent):.2f} / {float(limit):.2f}" if spent is not None and limit is not None else "—"

        text = (
            f"{icon} *{severity}: бюджет достиг {percent if percent is not None else '?'}%*\n\n"
            f"💰 Бюджет: {str(name)}\n"
            f"📋 Порог: {str(threshold)}\n"
            f"Использовано: {money}\n"
        )

        keyboard = (
            MenuBuilder()
            .add_button("Бюджеты", "menu:budgets", "🎯")
            .add_button("Закрыть", "noop", "✅")
            .build()
        )

        await self._send(chat_id=chat_id, text=text, reply_markup=keyboard)
        logger.info(
            "notification_sent",
            type="budget_alert",
            chat_id=chat_id,
            budget_id=budget_id,
            threshold=threshold,
        )

    async def send_quota_exhausted(
        self,
        chat_id: int,
        session: SessionResponse,
        account_id: str,
        reset_minutes: Optional[int] = None,
        thread_id: Optional[int] = None,
    ) -> None:
        """Send quota exhausted notification.

        Args:
            chat_id: Telegram chat ID
            session: Session
            account_id: Account ID
            reset_minutes: Minutes until quota reset
        """
        entity_id = f"session_{session.id}_quota"

        if await self._is_throttled(chat_id, "quota_exhausted", entity_id):
            logger.debug("notification_throttled", type="quota_exhausted", session_id=session.id)
            return

        text = (
            f"🔴 *Сессия остановлена*\n\n"
            f"Причина: Исчерпана квота\n"
            f"👤 Аккаунт: `{account_id}`\n"
            f"📁 Проект: `{session.project_id}`\n"
            f"🖥 Машина: `{session.owner_machine_id}`\n\n"
        )

        if reset_minutes is not None:
            text += f"⏰ Сброс через: {reset_minutes} мин\n"

        keyboard = _session_detail_keyboard(session.id, thread_id)

        try:
            await self._send(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
                thread_id=thread_id,
            )
            logger.info(
                "notification_sent",
                type="quota_exhausted",
                chat_id=chat_id,
                session_id=session.id,
            )
        except Exception as e:
            logger.error("notification_send_failed", error=str(e), chat_id=chat_id)

    async def send_session_completed(
        self,
        chat_id: int,
        session: SessionResponse,
        commit_sha: Optional[str] = None,
        cost: Optional[float] = None,
        thread_id: Optional[int] = None,
    ) -> None:
        """Send session completed notification.

        Args:
            chat_id: Telegram chat ID
            session: Session
            commit_sha: Git commit SHA
            cost: Total cost
        """
        entity_id = f"session_{session.id}_completed"

        if await self._is_throttled(chat_id, "session_completed", entity_id):
            logger.debug("notification_throttled", type="session_completed", session_id=session.id)
            return

        text = (
            f"✅ *Задача завершена*\n\n"
            f"📁 Проект: `{session.project_id}`\n"
            f"🖥 Машина: `{session.owner_machine_id}`\n"
        )

        if commit_sha:
            text += f"📝 Коммит: `{commit_sha[:8]}`\n"

        if cost is not None:
            text += f"💰 Использовано: {format_money(cost)}\n"

        keyboard = _session_detail_keyboard(session.id, thread_id)

        try:
            await self._send(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
                thread_id=thread_id,
            )
            logger.info(
                "notification_sent",
                type="session_completed",
                chat_id=chat_id,
                session_id=session.id,
            )
        except Exception as e:
            logger.error("notification_send_failed", error=str(e), chat_id=chat_id)

    async def send_session_failed(
        self,
        chat_id: int,
        session: SessionResponse,
        error: str,
        thread_id: int | None = None,
    ) -> None:
        """Send session failed notification.

        Args:
            chat_id: Telegram chat ID
            session: Session
            error: Error message
        """
        entity_id = f"session_{session.id}_failed"

        if await self._is_throttled(chat_id, "session_failed", entity_id):
            logger.debug("notification_throttled", type="session_failed", session_id=session.id)
            return

        text = (
            f"❌ *Сессия завершилась с ошибкой*\n\n"
            f"📁 Проект: `{session.project_id}`\n"
            f"🖥 Машина: `{session.owner_machine_id}`\n\n"
            f"❗ Ошибка: {error}\n"
        )

        keyboard = _session_detail_keyboard(session.id, thread_id)

        try:
            await self._send(chat_id=chat_id, text=text, reply_markup=keyboard, thread_id=thread_id)
            logger.info(
                "notification_sent",
                type="session_failed",
                chat_id=chat_id,
                session_id=session.id,
            )
        except Exception as e:
            logger.error("notification_send_failed", error=str(e), chat_id=chat_id)

    async def send_permission_request(
        self,
        chat_id: int,
        session: SessionResponse,
        permission_id: str,
        action: Optional[str],
        resources: list[str],
        expires_in: Optional[int] = None,
        metadata: Optional[dict] = None,
        thread_id: int | None = None,
    ) -> None:
        """Send a permission request with inline approve/deny buttons."""
        entity_id = f"permission_{permission_id}"
        if await self._is_throttled(chat_id, "session_waiting", entity_id):
            return

        text = (
            f"🔐 *Требуется разрешение*\n\n"
            f"📁 Проект: {session.project_id}\n"
            f"🖥 Машина: {session.owner_machine_id}\n"
            f"📂 Каталог: `{session.working_dir or '—'}`\n"
            f"⚙️ Действие: {permission_action_label(action)}\n\n"
            f"*Ресурсы:*\n"
            + "\n".join(f"• {str(item)}" for item in resources)
        )
        if metadata:
            text += f"\n\n*Метаданные:* `{str(metadata)[:300]}`"
        if expires_in:
            text += f"\n\n⏳ Истекает через ~{max(1, expires_in // 60)} мин"
        text += f"\nID запроса: `{permission_id}`"

        keyboard = (
            MenuBuilder()
            .add_button(
                "Разрешить", CallbackData.encode("perm", "approve", permission_id), "✅"
            )
            .add_button(
                "Разрешить всегда",
                CallbackData.encode("perm", "always", permission_id),
                "♾",
            )
            .add_button(
                "Отклонить", CallbackData.encode("perm", "deny", permission_id), "❌"
            )
            .add_button(
                "Изменения", CallbackData.encode("perm", "diff", permission_id), "📄"
            )
            .build()
        )

        message = await self._send(
            chat_id=chat_id, text=text, reply_markup=keyboard, thread_id=thread_id
        )
        if message is not None:
            message_id = getattr(message, "message_id", None)
            if isinstance(message_id, int):
                await self.interactive_store.record(
                    kind="permission",
                    entity_id=permission_id,
                    session_id=session.id,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    message_id=message_id,
                )
        logger.info(
            "notification_sent",
            type="permission_request",
            chat_id=chat_id,
            session_id=session.id,
            permission_id=permission_id,
        )

    @staticmethod
    def _field_keyboard(form_id: str, field_index: int, field: dict):
        builder = MenuBuilder()
        options = field.get("options") or []
        for option_index, option in enumerate(options[:10]):
            if not isinstance(option, dict):
                continue
            label = str(option.get("label") or option.get("value") or "—")[:60]
            builder.add_button(
                label,
                CallbackData.encode(
                    "form", "answer", form_id, str(field_index), str(option_index)
                ),
                "◻️",
            )
        if field_accepts_text(field):
            label = "✍️ Свой ответ" if options else "✍️ Ввести ответ"
            builder.add_button(
                label,
                CallbackData.encode("form", "text", form_id, str(field_index)),
                "",
            )
        return builder.build()

    async def send_form_request(
        self, chat_id: int, session: SessionResponse, form: dict, thread_id: int | None = None
    ) -> None:
        """Send an agent question/form notification.

        Multi-field forms are sent as one message per question; answers are
        accumulated in topic state and submitted together because the OpenCode
        form API rejects partial answers that miss a required field.
        """
        form_id = form.get("form_id") or form.get("id")
        entity_id = f"form_{form_id}"
        if await self._is_throttled(chat_id, "session_waiting", entity_id):
            return

        fields = [field for field in (form.get("fields") or []) if isinstance(field, dict)]
        if not fields:
            return

        if len(fields) == 1:
            text = create_form_card(session, form)
            keyboard = self._field_keyboard(form_id, 0, fields[0])
            message = await self._send(
                chat_id=chat_id,
                text=truncate(text),
                reply_markup=keyboard,
                thread_id=thread_id,
            )
            if message is not None:
                message_id = getattr(message, "message_id", None)
                if isinstance(message_id, int):
                    await self.interactive_store.record(
                        kind="form",
                        entity_id=form_id,
                        session_id=session.id,
                        chat_id=chat_id,
                        thread_id=thread_id,
                        message_id=message_id,
                    )
        else:
            messages: dict[str, int] = {}
            for index, field in enumerate(fields):
                text = create_form_field_card(
                    session, form, field, index, len(fields)
                )
                message = await self._send(
                    chat_id=chat_id,
                    text=truncate(text),
                    reply_markup=self._field_keyboard(form_id, index, field),
                    thread_id=thread_id,
                )
                if message is not None:
                    message_id = getattr(message, "message_id", None)
                    if isinstance(message_id, int):
                        messages[str(index)] = message_id
                        await self.interactive_store.record(
                            kind="form",
                            entity_id=form_id,
                            session_id=session.id,
                            chat_id=chat_id,
                            thread_id=thread_id,
                            message_id=message_id,
                        )

            keys = [
                field.get("key") or str(index)
                for index, field in enumerate(fields)
            ]
            required = [
                field.get("key") or str(index)
                for index, field in enumerate(fields)
                if field.get("required")
            ] or keys
            if self.topic_store and thread_id is not None:
                await self.topic_store.set_state(
                    chat_id,
                    thread_id,
                    "form_answers",
                    {
                        "form_id": form_id,
                        "keys": keys,
                        "required": required,
                        "answers": {},
                        "labels": {},
                        "messages": messages,
                        "pending_text": None,
                    },
                )

        logger.info(
            "notification_sent",
            type="form_request",
            chat_id=chat_id,
            session_id=session.id,
            form_id=form_id,
        )

    async def send_session_transferred(
        self,
        chat_id: int,
        session: SessionResponse,
        from_machine: Optional[str],
        to_machine: Optional[str],
        thread_id: int | None = None,
    ) -> None:
        """Send a session transfer notification."""
        entity_id = f"session_{session.id}_transfer"
        if await self._is_throttled(chat_id, "session_transferred", entity_id):
            return

        text = (
            f"🔄 *Сессия перенесена*\n\n"
            f"📁 Проект: {session.project_id}\n"
            f"🖥 Было: {from_machine or '—'}\n"
            f"🖥 Стало: {to_machine or session.owner_machine_id}\n"
            f"🔢 Поколение lease: {session.lease_epoch}\n"
        )
        keyboard = _session_detail_keyboard(session.id, thread_id)
        await self._send(chat_id=chat_id, text=text, reply_markup=keyboard, thread_id=thread_id)
        logger.info(
            "notification_sent",
            type="session_transferred",
            chat_id=chat_id,
            session_id=session.id,
        )

    async def send_snapshot(self, chat_id: int, snapshot: dict) -> None:
        """Send the reconnect state summary."""
        sessions = snapshot.get("sessions") or []
        permissions = snapshot.get("permissions") or []
        if not sessions and not permissions:
            return

        lines = ["🔄 *Состояние после переподключения*\n"]
        lines.append(f"Активных сессий: *{len(sessions)}*")
        for session in sessions[:5]:
            status = session.get("status", "?")
            lines.append(
                f"• `{session.get('id')}` — {status} · "
                f"{session.get('project_id')}"
            )
        if permissions:
            lines.append(f"\nОжидают разрешения: *{len(permissions)}*")
            for permission in permissions[:5]:
                lines.append(
                    f"• `{permission.get('runtime_permission_id')}` — "
                    f"{permission.get('action')}"
                )

        keyboard = (
            MenuBuilder()
            .add_button("Сессии", "menu:sessions", "⚡")
            .add_button("Главное меню", "menu:main", "🏠")
            .build()
        )
        await self._send(chat_id=chat_id, text="\n".join(lines), reply_markup=keyboard)
        logger.info(
            "notification_sent",
            type="snapshot",
            chat_id=chat_id,
            sessions=len(sessions),
            permissions=len(permissions),
        )
