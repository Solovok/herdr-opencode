"""Telegram forum-topic transport for logical sessions."""

from __future__ import annotations

from typing import Optional

import asyncio

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, RetryAfter

from ..markdown import render_v2, to_plain
from ..rich import send_rich_message

from ..menu import CallbackData
from ..topics.store import TopicStore


def _title(value: str) -> str:
    value = " ".join(value.split())
    return value[:120] or "session"


PANEL_LEGEND = (
    "⏸ Пауза — приостановить сессию.\n"
    "✅ Завершить — закончить задачу, тема останется.\n"
    "🗄 В архив — убрать из активных, закрыть pane и удалить тему; "
    "история сохранится в «Истории»."
)


def build_panel(session_id: Optional[str] = None) -> InlineKeyboardMarkup:
    """Pinned control panel for one session topic.

    Session identity is resolved from the thread on every callback, so the
    panel keeps working after a pane switches to another OpenCode session.
    The argument is kept for backward compatibility with older callers.
    """
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "⏸ Пауза",
                    callback_data=CallbackData.encode("tpanel", "pause"),
                ),
                InlineKeyboardButton(
                    "✅ Завершить",
                    callback_data=CallbackData.encode("tpanel", "complete"),
                ),
            ],
            [
                InlineKeyboardButton(
                    "🔄 Sync",
                    callback_data=CallbackData.encode("tpanel", "sync"),
                ),
                InlineKeyboardButton(
                    "🔄 Перенести",
                    callback_data=CallbackData.encode("tpanel", "transfer"),
                ),
            ],
            [
                InlineKeyboardButton(
                    "📋 Инфо",
                    callback_data=CallbackData.encode("tpanel", "info"),
                ),
                InlineKeyboardButton(
                    "🗄 В архив",
                    callback_data=CallbackData.encode("tpanel", "archive"),
                ),
            ],
            [
                InlineKeyboardButton(
                    "❓ Что делают кнопки",
                    callback_data=CallbackData.encode("tpanel", "help"),
                ),
            ],
        ]
    )


DELIVERED_TEXT = "✅ Принято!"
WORKING_TEXT = f"{DELIVERED_TEXT}\n⏳ Работаю ..."


class ForumTopicService:
    """Create, route and archive Telegram forum topics."""

    def __init__(
        self,
        bot: Bot,
        store: TopicStore,
        chat_id: int,
        pin_panel: bool = True,
    ):
        self.bot = bot
        self.store = store
        self.chat_id = chat_id
        self.pin_panel = pin_panel
        self._pending_threads: set[int] = set()

    async def _send_text(
        self,
        *,
        chat_id: int,
        thread_id: int | None,
        text: str,
        reply_markup=None,
        disable_notification: bool = False,
    ):
        kwargs = {"chat_id": chat_id, "reply_markup": reply_markup}
        if thread_id is not None:
            kwargs["message_thread_id"] = thread_id
        if disable_notification:
            kwargs["disable_notification"] = True
        for attempt in range(3):
            try:
                return await self.bot.send_message(
                    **kwargs,
                    text=render_v2(text),
                    parse_mode="MarkdownV2",
                )
            except RetryAfter as exc:
                if attempt == 2:
                    raise
                await asyncio.sleep(exc.retry_after + 1)
            except BadRequest as exc:
                message = str(exc).lower()
                if "parse entities" not in message and "can't find end" not in message:
                    raise
                return await self.bot.send_message(**kwargs, text=to_plain(text))

    def is_pending(self, thread_id: int) -> bool:
        return thread_id in self._pending_threads

    async def create(
        self,
        *,
        session_id: str,
        title: str,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        pane_id: Optional[str] = None,
        intro_text: Optional[str] = None,
    ):
        topic = await self.bot.create_forum_topic(
            chat_id=self.chat_id, name=_title(title)
        )
        thread_id = topic.message_thread_id
        self._pending_threads.add(thread_id)
        try:
            record = await self.store.bind(
                chat_id=self.chat_id,
                thread_id=thread_id,
                session_id=session_id,
                title=_title(title),
                project_id=project_id,
                machine_id=machine_id,
                pane_id=pane_id,
            )
            panel = await self._send_text(
                chat_id=self.chat_id,
                thread_id=thread_id,
                text=(
                    (intro_text or f"Сессия `{session_id}` открыта.")
                    + "\n\nОбычный текст уходит модели.\n\n"
                    + PANEL_LEGEND
                ),
                reply_markup=build_panel(session_id),
            )
            if self.pin_panel:
                try:
                    await self.bot.pin_chat_message(
                        chat_id=self.chat_id,
                        message_id=panel.message_id,
                        disable_notification=True,
                    )
                except Exception:
                    pass
            return record
        finally:
            self._pending_threads.discard(thread_id)

    async def bind_existing(
        self,
        *,
        thread_id: int,
        session_id: str,
        title: str,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        pane_id: Optional[str] = None,
        intro_text: Optional[str] = None,
    ):
        """Bind an already-created user topic to a session."""
        record = await self.store.bind(
            chat_id=self.chat_id,
            thread_id=thread_id,
            session_id=session_id,
            title=_title(title),
            project_id=project_id,
            machine_id=machine_id,
            pane_id=pane_id,
        )
        panel = await self._send_text(
            chat_id=self.chat_id,
            thread_id=thread_id,
            text=(
                (intro_text or f"Сессия `{session_id}` привязана.")
                + "\n\nОбычный текст уходит модели.\n\n"
                + PANEL_LEGEND
            ),
            reply_markup=build_panel(session_id),
        )
        if self.pin_panel:
            try:
                await self.bot.pin_chat_message(
                    chat_id=self.chat_id,
                    message_id=panel.message_id,
                    disable_notification=True,
                )
            except Exception:
                pass
        return record

    async def send(
        self,
        session_id: str,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ):
        record = await self.store.get_by_session(session_id)
        if not record or record.state != "active":
            raise RuntimeError(f"No active Telegram topic for {session_id}")
        return await self._send_text(
            chat_id=record.chat_id,
            thread_id=record.thread_id,
            text=text,
            reply_markup=reply_markup,
        )

    async def send_rich(
        self,
        session_id: str,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ):
        """Send model output as rich messages, with MarkdownV2 fallback."""
        record = await self.store.get_by_session(session_id)
        if not record or record.state != "active":
            raise RuntimeError(f"No active Telegram topic for {session_id}")
        return await send_rich_message(
            self.bot,
            chat_id=record.chat_id,
            thread_id=record.thread_id,
            text=text,
            reply_markup=reply_markup,
        )

    async def mark_delivered(
        self, session_id: str, chat_id: int, thread_id: int
    ) -> None:
        """Show a delivery check under the prompt, without a reaction."""
        status = await self.store.get_status_by_session(session_id)
        if status is not None:
            try:
                await self.bot.edit_message_text(
                    chat_id=status.chat_id,
                    message_id=status.message_id,
                    text=DELIVERED_TEXT,
                )
                return
            except Exception:
                # The user may have deleted the previous status message.
                await self.store.clear_status(session_id)

        message = await self._send_text(
            chat_id=chat_id,
            thread_id=thread_id,
            text=DELIVERED_TEXT,
            disable_notification=True,
        )
        await self.store.set_status(
            chat_id=chat_id,
            thread_id=thread_id,
            session_id=session_id,
            message_id=message.message_id,
        )

    async def mark_working(self, session_id: str) -> None:
        """Add the static hourglass line under the delivery check."""
        status = await self.store.get_status_by_session(session_id)
        if status is None:
            return
        try:
            await self.bot.edit_message_text(
                chat_id=status.chat_id,
                message_id=status.message_id,
                text=WORKING_TEXT,
            )
        except Exception:
            # A very fast response may already have removed the message.
            await self.store.clear_status(session_id)

    async def mark_working_later(self, session_id: str, delay: float = 0.7) -> None:
        """Keep the delivery check visible briefly before switching states."""
        await asyncio.sleep(delay)
        await self.mark_working(session_id)

    async def send_answer_link(
        self, session_id: str, message_id: int
    ) -> None:
        """Point the topic at an answer that streaming delivered in place.

        Uses HTML because MarkdownV2 escaping would mangle the URL, and topic
        links need the ``/<thread>/<message>`` form to open the right topic.
        """
        record = await self.store.get_by_session(session_id)
        if not record or record.state != "active":
            return
        chat = str(record.chat_id)
        internal = chat[4:] if chat.startswith("-100") else chat
        url = f"https://t.me/c/{internal}/{record.thread_id}/{message_id}"
        await self.bot.send_message(
            chat_id=record.chat_id,
            message_thread_id=record.thread_id,
            text=f'✅ Готово · <a href="{url}">смотреть ответ</a>',
            parse_mode="HTML",
        )

    async def finish_working(self, session_id: str) -> None:
        """Remove the working message once the agent produced a result."""
        status = await self.store.get_status_by_session(session_id)
        if status is None:
            return
        try:
            await self.bot.delete_message(
                chat_id=status.chat_id,
                message_id=status.message_id,
            )
        except Exception:
            pass
        finally:
            await self.store.clear_status(session_id)

    async def rename(self, session_id: str, title: str) -> None:
        record = await self.store.get_by_session(session_id)
        if not record:
            raise RuntimeError(f"No Telegram topic for {session_id}")
        await self.bot.edit_forum_topic(
            chat_id=record.chat_id,
            message_thread_id=record.thread_id,
            name=_title(title),
        )
        await self.store.update_title(record.thread_id, _title(title))

    async def rebind(
        self,
        *,
        old_session_id: Optional[str],
        new_session_id: str,
        project_id: Optional[str] = None,
        machine_id: Optional[str] = None,
        pane_id: Optional[str] = None,
        session_title: Optional[str] = None,
    ):
        """Make the pane's topic follow the session currently shown in it."""
        if old_session_id:
            await self.finish_working(old_session_id)
        old = (
            await self.store.get_by_session(old_session_id)
            if old_session_id
            else None
        )
        new = await self.store.get_by_session(new_session_id)

        if old is None:
            if new and new.state == "active":
                return None
            title = (
                f"{project_id or 'session'} · {machine_id or 'machine'} · "
                f"{new_session_id[-6:]}"
            )
            return await self.create(
                session_id=new_session_id,
                title=title,
                project_id=project_id,
                machine_id=machine_id,
                pane_id=pane_id,
                intro_text=(
                    f"🪟 Импортирована сессия {new_session_id}.\n"
                    f"Проект: {project_id or '—'}\n"
                    f"Машина: {machine_id or '—'}\n"
                    f"Pane: {pane_id or '—'}"
                ),
            )

        if new is not None and new.id != old.id and new.state == "active":
            # Never close or steal a topic the user may already be reading.
            # Point to the canonical topic instead of creating a duplicate.
            await self._send_text(
                chat_id=old.chat_id,
                thread_id=old.thread_id,
                text=(
                    "🔄 *Активная сессия уже открыта в другой теме*\n\n"
                    f"Сессия: `{new_session_id}`\n"
                    f"Тема: `{new.thread_id}`\n\n"
                    "Эта тема не переключена, чтобы не дублировать сессию."
                ),
            )
            return None

        old_suffix = old.session_id[-6:]
        title = old.title
        auto_title = bool(old_suffix and old_suffix in old.title)
        if auto_title:
            title = (
                f"{project_id or old.project_id or 'session'} · "
                f"{machine_id or old.machine_id or 'machine'} · "
                f"{new_session_id[-6:]}"
            )

        record = await self.store.rebind(
            old_session_id=old_session_id,
            new_session_id=new_session_id,
            title=title,
            project_id=project_id or old.project_id,
            machine_id=machine_id or old.machine_id,
            pane_id=pane_id or old.pane_id,
        )
        if record is None:
            return None

        if auto_title:
            try:
                await self.bot.edit_forum_topic(
                    chat_id=record.chat_id,
                    message_thread_id=record.thread_id,
                    name=_title(title),
                )
            except Exception:
                pass

        await self._send_text(
            chat_id=record.chat_id,
            thread_id=record.thread_id,
            text=(
                "🔄 *Сессия в pane изменилась*\n\n"
                f"Было: `{old_session_id}`\n"
                f"Стало: `{new_session_id}`\n"
                f"Проект: {record.project_id or '—'}\n"
                f"Pane: `{record.pane_id or '—'}`\n\n"
                "Дальше текст и уведомления этой темы идут в новую сессию."
                + (f"\n_{session_title}_" if session_title else "")
            ),
        )
        return record

    async def archive(self, session_id: str) -> None:
        record = await self.store.get_by_session(session_id)
        if not record or record.state != "active":
            return
        await self.finish_working(session_id)
        try:
            await self.bot.delete_forum_topic(
                chat_id=record.chat_id,
                message_thread_id=record.thread_id,
            )
        finally:
            await self.store.mark_closed(session_id)

    async def close(self, session_id: str) -> None:
        record = await self.store.get_by_session(session_id)
        if not record:
            return
        await self.bot.close_forum_topic(
            chat_id=record.chat_id,
            message_thread_id=record.thread_id,
        )
        await self.store.mark_closed(session_id)
