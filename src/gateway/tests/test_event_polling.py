"""Tests for event polling, cursor persistence and deduplication."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.db import Database
from gateway.db.models import EventCursor, ProcessedEvent
from gateway.notifications.poller import EventPoller, GLOBAL_CURSOR_KEY
from gateway.topics.store import TopicStore


def make_config():
    return SimpleNamespace(
        notifications=SimpleNamespace(throttle_seconds=300),
        event_polling=SimpleNamespace(
            enabled=True, interval_seconds=1, batch_size=50,
            max_cursor_age_hours=24
        ),
        telegram=SimpleNamespace(whitelist_chat_ids=[]),
        streaming=SimpleNamespace(
            delivery_wait_seconds=3.0, final_notice_seconds=120.0
        ),
    )


async def make_poller():
    db = Database(":memory:")
    await db.create_tables()
    bot_app = Mock()
    bot_app.bot = AsyncMock()
    orchestrator = Mock()
    poller = EventPoller(
        orchestrator=orchestrator, bot_app=bot_app, db=db, config=make_config()
    )
    return poller, db


@pytest.mark.asyncio
class TestEventPollerState:
    async def test_cursor_roundtrip(self):
        poller, db = await make_poller()
        assert await poller._load_cursor() == (None, "")
        await poller._save_cursor("2026-10-26T00:00:00+00:00", "evt-1")
        assert await poller._load_cursor() == (
            "2026-10-26T00:00:00+00:00",
            "evt-1",
        )
        await poller._save_cursor("2026-10-26T00:01:00+00:00", "evt-2")
        assert await poller._load_cursor() == (
            "2026-10-26T00:01:00+00:00",
            "evt-2",
        )
        async with db.get_session() as session:
            rows = (await session.execute(EventCursor.__table__.select())).fetchall()
            assert len(rows) == 1
        await db.close()

    async def test_deduplication_marker(self):
        poller, db = await make_poller()
        assert await poller._is_processed("evt-1") is False
        await poller._mark_processed("evt-1", "session.created")
        assert await poller._is_processed("evt-1") is True
        await db.close()

    async def test_permission_event_sends_notification(self):
        poller, db = await make_poller()
        session = SimpleNamespace(id="sess-1", project_id="proj-1")
        poller.orchestrator.get_session = AsyncMock(return_value=session)
        poller.subscription_manager.get_subscribers = AsyncMock(return_value=[123])
        poller.notification_sender.send_permission_request = AsyncMock()

        await poller._process_event(
            {
                "event_id": "evt-1",
                "logical_session_id": "sess-1",
                "event_type": "session.permission_requested",
                "payload": {
                    "permission_id": "per_1",
                    "action": "shell",
                    "resources": ["echo hi"],
                    "expires_in_seconds": 300,
                },
            }
        )

        poller.notification_sender.send_permission_request.assert_awaited_once()
        kwargs = poller.notification_sender.send_permission_request.await_args.kwargs
        assert kwargs["chat_id"] == 123
        assert kwargs["permission_id"] == "per_1"
        await db.close()

    async def test_budget_event_uses_payload(self):
        poller, db = await make_poller()
        poller.subscription_manager.get_subscribers = AsyncMock(return_value=[123])
        poller.notification_sender.send_budget_threshold = AsyncMock()

        await poller._process_event(
            {
                "event_id": "evt-2",
                "logical_session_id": "sess-1",
                "event_type": "session.budget_soft_threshold_reached",
                "payload": {
                    "budget_id": "budget-1",
                    "budget_name": "Monthly",
                    "threshold": "soft",
                    "spent_amount": 8.0,
                    "limit_amount": 10.0,
                    "percent_used": 80,
                },
            }
        )

        poller.notification_sender.send_budget_threshold.assert_awaited_once()
        await db.close()

    async def test_unknown_event_is_ignored(self):
        poller, db = await make_poller()
        await poller._process_event(
            {
                "event_id": "evt-3",
                "logical_session_id": "sess-1",
                "event_type": "session.message_added",
                "payload": {},
            }
        )
        await db.close()

    async def test_archived_or_detached_session_does_not_fall_back_to_general(self):
        poller, db = await make_poller()
        store = TopicStore(db)
        poller.topic_store = store
        poller.subscription_manager.get_subscribers = AsyncMock(return_value=[123])

        await store.bind(
            chat_id=123,
            thread_id=10,
            session_id="sess-archived",
            title="archived",
        )
        await store.mark_closed("sess-archived")
        assert (
            await poller._session_targets("sess-archived", "session_waiting") == []
        )

        await store.suppress("sess-detached", replaced_by="sess-new")
        assert (
            await poller._session_targets("sess-detached", "session_waiting") == []
        )
        poller.subscription_manager.get_subscribers.assert_not_awaited()
        await db.close()

    async def test_pane_switch_event_rebinds_topic(self):
        poller, db = await make_poller()
        poller.forum_service = Mock()
        poller.forum_service.rebind = AsyncMock(return_value=Mock())
        poller.topic_store = TopicStore(db)

        await poller._process_event(
            {
                "event_id": "evt-pane",
                "logical_session_id": "sess-new",
                "event_type": "session.pane_switched",
                "payload": {
                    "old_session_id": "sess-old",
                    "new_session_id": "sess-new",
                    "project_id": "project",
                    "machine_id": "laptop",
                    "pane_id": "w1:p1",
                    "session_title": "Important dialog",
                },
            }
        )

        kwargs = poller.forum_service.rebind.await_args.kwargs
        assert kwargs["old_session_id"] == "sess-old"
        assert kwargs["new_session_id"] == "sess-new"
        assert kwargs["pane_id"] == "w1:p1"
        await db.close()


@pytest.mark.asyncio
async def test_send_snapshot_delivers_to_subscribers():
    poller, db = await make_poller()
    poller.orchestrator.get_snapshot = AsyncMock(
        return_value={
            "sessions": [{"id": "sess-1", "status": "running", "project_id": "p"}],
            "permissions": [],
        }
    )
    poller.subscription_manager.get_all_subscribers = AsyncMock(return_value=[123])
    poller.notification_sender.send_snapshot = AsyncMock()

    await poller._send_snapshot()

    poller.notification_sender.send_snapshot.assert_awaited_once()
    await db.close()


@pytest.mark.asyncio
async def test_chat_mode_forwards_assistant_message():
    from gateway.db.models import UserState

    poller, db = await make_poller()
    poller.bot_app.bot.do_api_request = AsyncMock(return_value={"message_id": 1})
    async with db.get_session() as session:
        session.add(
            UserState(
                user_id=123,
                state="chat_mode",
                data={"session_id": "sess-1", "chat_id": 123},
            )
        )
        await session.commit()

    await poller._process_event(
        {
            "event_id": "evt-chat",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {"role": "assistant", "text": "hello from agent"},
        }
    )

    poller.bot_app.bot.do_api_request.assert_awaited_once()
    args = poller.bot_app.bot.do_api_request.await_args.args
    kwargs = args[1]
    assert args[0] == "sendRichMessage"
    assert kwargs["chat_id"] == 123
    assert "hello from agent" in kwargs["rich_message"]["markdown"]
    buttons = [
        button.callback_data
        for row in kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert "chat:exit" in buttons
    await db.close()


@pytest.mark.asyncio
async def test_chat_mode_skips_final_when_stream_delivered():
    from gateway.db.models import UserState

    poller, db = await make_poller()
    poller.bot_app.bot.do_api_request = AsyncMock(return_value={"message_id": 1})
    poller.stream_manager = Mock()
    poller.stream_manager.was_delivered = Mock(return_value=True)
    poller.stream_manager.wait_for_delivery = AsyncMock(return_value=True)
    poller.stream_manager.is_active = Mock(return_value=False)
    async with db.get_session() as session:
        session.add(
            UserState(
                user_id=123,
                state="chat_mode",
                data={"session_id": "sess-1", "chat_id": 123},
            )
        )
        await session.commit()

    await poller._process_event(
        {
            "event_id": "evt-chat-streamed",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {
                "role": "assistant",
                "text": "already streamed",
                "runtime_message_id": "msg-1",
            },
        }
    )

    poller.bot_app.bot.do_api_request.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_chat_message_keeps_final_text_after_tool_markers():
    from gateway.db.models import UserState

    poller, db = await make_poller()
    poller.bot_app.bot.do_api_request = AsyncMock(return_value={"message_id": 1})
    async with db.get_session() as session:
        session.add(
            UserState(
                user_id=123,
                state="chat_mode",
                data={"session_id": "sess-1", "chat_id": 123},
            )
        )
        await session.commit()

    await poller._process_event(
        {
            "event_id": "evt-chat-mixed",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {
                "role": "assistant",
                "text": "[tool] shell (completed)\nFinal answer",
            },
        }
    )

    poller.bot_app.bot.do_api_request.assert_awaited_once()
    kwargs = poller.bot_app.bot.do_api_request.await_args.args[1]
    assert "Final answer" in kwargs["rich_message"]["markdown"]
    assert "[tool]" not in kwargs["rich_message"]["markdown"]
    await db.close()


@pytest.mark.asyncio
async def test_topic_assistant_message_uses_rich_sender():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(state="active")
    )
    poller.forum_service = Mock()
    poller.forum_service.send_rich = AsyncMock()
    poller.forum_service.send = AsyncMock()
    poller.forum_service.finish_working = AsyncMock()

    await poller._process_event(
        {
            "event_id": "evt-topic-rich",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {"role": "assistant", "text": "## Итог\n\nГотово."},
        }
    )

    poller.forum_service.send_rich.assert_awaited_once_with(
        "sess-1", "## Итог\n\nГотово."
    )
    poller.forum_service.send.assert_not_awaited()
    poller.forum_service.finish_working.assert_awaited_once_with("sess-1")
    await db.close()


def test_human_text_preserves_blank_lines_and_hard_breaks():
    from gateway.notifications.poller import _human_text

    text = "Первая строка  \nвторая\n\n## Заголовок\n\n- пункт"
    assert _human_text(text) == text
    assert _human_text("[tool] shell\n\nФинал") == "Финал"
    fenced = "Как выглядит маркер:\n\n```\n[tool] bash (completed)\n```\n\nКонец"
    assert "[tool] bash" in _human_text(fenced)


@pytest.mark.asyncio
async def test_topic_assistant_message_skips_when_stream_delivered():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(state="active")
    )
    poller.forum_service = Mock()
    poller.forum_service.send_rich = AsyncMock()
    poller.forum_service.send = AsyncMock()
    poller.forum_service.finish_working = AsyncMock()
    poller.stream_manager = Mock()
    poller.stream_manager.was_delivered = Mock(return_value=True)
    poller.stream_manager.wait_for_delivery = AsyncMock(return_value=True)
    poller.stream_manager.is_active = Mock(return_value=False)

    await poller._process_event(
        {
            "event_id": "evt-topic-streamed",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {
                "role": "assistant",
                "text": "already streamed",
                "runtime_message_id": "msg-1",
            },
        }
    )

    poller.forum_service.send_rich.assert_not_awaited()
    poller.forum_service.finish_working.assert_awaited_once_with("sess-1")
    await db.close()


@pytest.mark.asyncio
async def test_topic_long_assistant_message_is_not_truncated():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(state="active")
    )
    poller.forum_service = Mock()
    poller.forum_service.send_rich = AsyncMock()
    poller.forum_service.send = AsyncMock()
    poller.forum_service.finish_working = AsyncMock()
    long_text = "A" * 5_000

    await poller._process_event(
        {
            "event_id": "evt-topic-long",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {"role": "assistant", "text": long_text},
        }
    )

    sent = poller.forum_service.send_rich.await_args.args[1]
    assert len(sent) == 5_000
    assert not sent.endswith("…")
    await db.close()


@pytest.mark.asyncio
async def test_pure_tool_message_is_ignored():
    from gateway.db.models import UserState

    poller, db = await make_poller()
    async with db.get_session() as session:
        session.add(
            UserState(
                user_id=123,
                state="chat_mode",
                data={"session_id": "sess-1", "chat_id": 123},
            )
        )
        await session.commit()

    await poller._process_event(
        {
            "event_id": "evt-chat-tool",
            "logical_session_id": "sess-1",
            "event_type": "session.message_added",
            "payload": {"role": "assistant", "text": "[tool] shell (completed)"},
        }
    )

    poller.bot_app.bot.send_message.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_permission_resolved_event_edits_stored_message():
    poller, db = await make_poller()
    await poller.interactive_store.record(
        kind="permission",
        entity_id="per_1",
        session_id="sess-1",
        chat_id=123,
        thread_id=None,
        message_id=55,
    )
    poller.bot_app.bot.edit_message_text = AsyncMock()

    await poller._process_event(
        {
            "event_id": "evt-permission-resolved",
            "logical_session_id": "sess-1",
            "event_type": "session.permission_resolved",
            "payload": {
                "session_id": "sess-1",
                "permission_id": "per_1",
                "approved": True,
            },
        }
    )

    poller.bot_app.bot.edit_message_text.assert_awaited_once()
    kwargs = poller.bot_app.bot.edit_message_text.await_args.kwargs
    assert kwargs["chat_id"] == 123
    assert kwargs["message_id"] == 55
    assert "Разрешено" in kwargs["text"]
    assert list(kwargs["reply_markup"].inline_keyboard) == []
    assert await poller.interactive_store.list_pending(
        "permission", "per_1"
    ) == []
    await db.close()


@pytest.mark.asyncio
async def test_form_resolved_event_edits_stored_messages():
    poller, db = await make_poller()
    for message_id in (60, 61):
        await poller.interactive_store.record(
            kind="form",
            entity_id="form_1",
            session_id="sess-1",
            chat_id=123,
            thread_id=None,
            message_id=message_id,
        )
    poller.bot_app.bot.edit_message_text = AsyncMock()

    await poller._process_event(
        {
            "event_id": "evt-form-resolved",
            "logical_session_id": "sess-1",
            "event_type": "session.form_resolved",
            "payload": {
                "session_id": "sess-1",
                "form_id": "form_1",
                "reason": "resolved_externally",
            },
        }
    )

    assert poller.bot_app.bot.edit_message_text.await_count == 2
    assert await poller.interactive_store.list_pending("form", "form_1") == []
    await db.close()


@pytest.mark.asyncio
async def test_pane_closed_event_notifies_topic_with_actions():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.update_pane = AsyncMock()
    poller.forum_service = Mock()
    poller.forum_service.send = AsyncMock()
    poller.orchestrator.get_session = AsyncMock(
        return_value=SimpleNamespace(
            owner_machine_id="laptop",
            herdr_pane_id=None,
            archived_at=None,
        )
    )

    await poller._process_event(
        {
            "event_id": "evt-pane-closed",
            "logical_session_id": "sess-1",
            "event_type": "session.pane_closed",
            "payload": {
                "session_id": "sess-1",
                "pane_id": "w1:p1",
                "machine_id": "laptop",
            },
        }
    )

    poller.topic_store.update_pane.assert_awaited_once_with("sess-1", None)
    kwargs = poller.forum_service.send.await_args.kwargs
    buttons = [
        button.callback_data
        for row in kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert "tpanel:open" in buttons
    assert "tpanel:archive" in buttons
    await db.close()


@pytest.mark.asyncio
async def test_pane_closed_after_transfer_is_silent():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.update_pane = AsyncMock()
    poller.forum_service = Mock()
    poller.forum_service.send = AsyncMock()
    poller.orchestrator.get_session = AsyncMock(
        return_value=SimpleNamespace(
            owner_machine_id="desktop",
            herdr_pane_id="w2:p1",
            archived_at=None,
        )
    )

    await poller._process_event(
        {
            "event_id": "evt-pane-closed-transfer",
            "logical_session_id": "sess-1",
            "event_type": "session.pane_closed",
            "payload": {
                "session_id": "sess-1",
                "pane_id": "w1:p1",
                "machine_id": "laptop",
            },
        }
    )

    poller.topic_store.update_pane.assert_awaited_once_with("sess-1", "w2:p1")
    poller.forum_service.send.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_archived_event_deletes_active_topic():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(state="active")
    )
    poller.forum_service = Mock()
    poller.forum_service.archive = AsyncMock()

    await poller._process_event(
        {
            "event_id": "evt-archived",
            "logical_session_id": "sess-1",
            "event_type": "session.archived",
            "payload": {"session_id": "sess-1"},
        }
    )

    poller.forum_service.archive.assert_awaited_once_with("sess-1")
    await db.close()


@pytest.mark.asyncio
async def test_archived_event_skips_closed_topic():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(state="closed")
    )
    poller.forum_service = Mock()
    poller.forum_service.archive = AsyncMock()

    await poller._process_event(
        {
            "event_id": "evt-archived-closed",
            "logical_session_id": "sess-1",
            "event_type": "session.archived",
            "payload": {"session_id": "sess-1"},
        }
    )

    poller.forum_service.archive.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_session_transferred_in_topic_is_silent_and_retitles():
    poller, db = await make_poller()
    poller.topic_store = Mock()
    poller.topic_store.get_by_session = AsyncMock(
        return_value=SimpleNamespace(
            state="active", title="proj · laptop · sess-1"
        )
    )
    poller.topic_store.update_pane = AsyncMock()
    poller.forum_service = Mock()
    poller.forum_service.rename = AsyncMock()
    poller.forum_service.finish_working = AsyncMock()
    poller.notification_sender.send_session_transferred = AsyncMock()
    poller.orchestrator.get_session = AsyncMock(
        return_value=SimpleNamespace(
            id="sess-1",
            project_id="proj",
            owner_machine_id="desktop",
            herdr_pane_id="w2:p1",
            archived_at=None,
            lease_epoch=4,
        )
    )

    await poller._process_event(
        {
            "event_id": "evt-transferred-topic",
            "logical_session_id": "sess-1",
            "event_type": "session.runtime_transferred",
            "payload": {
                "session_id": "sess-1",
                "from_machine": "laptop",
                "to_machine": "desktop",
            },
        }
    )

    poller.notification_sender.send_session_transferred.assert_not_awaited()
    poller.topic_store.update_pane.assert_awaited_once_with("sess-1", "w2:p1")
    poller.forum_service.rename.assert_awaited_once_with(
        "sess-1", "proj · desktop · sess-1"
    )
    poller.forum_service.finish_working.assert_awaited_once_with("sess-1")
    await db.close()


@pytest.mark.asyncio
async def test_session_restored_reopens_archived_topic():
    """A snapshot restore must bring the archived topic back to life."""
    from gateway.topics.store import TopicStore

    poller, db = await make_poller()
    store = TopicStore(db)
    poller.topic_store = store
    poller.forum_service = Mock()
    poller.forum_service.send = AsyncMock()
    poller.forum_service.create = AsyncMock()
    poller.orchestrator.get_session = AsyncMock(
        return_value=SimpleNamespace(
            id="sess-1",
            project_id="demo",
            owner_machine_id="desktop",
            herdr_pane_id="w1:p1",
        )
    )

    await store.bind(
        chat_id=-100, thread_id=10, session_id="sess-1", title="old"
    )
    await store.mark_closed("sess-1")

    await poller._process_event(
        {
            "event_id": "evt-restored",
            "logical_session_id": "sess-1",
            "event_type": "session.restored",
            "payload": {"session_id": "sess-1"},
        }
    )

    record = await store.get_by_session("sess-1")
    assert record.state == "active"
    assert record.closed_at is None
    poller.forum_service.create.assert_not_awaited()
    poller.forum_service.send.assert_awaited_once()
    await db.close()


@pytest.mark.asyncio
async def test_session_restored_creates_topic_when_none_exists():
    from gateway.topics.store import TopicStore

    poller, db = await make_poller()
    poller.topic_store = TopicStore(db)
    poller.forum_service = Mock()
    poller.forum_service.create = AsyncMock(return_value=Mock())
    poller.forum_service.send = AsyncMock()
    poller.orchestrator.get_session = AsyncMock(
        return_value=SimpleNamespace(
            id="sess-1",
            project_id="demo",
            owner_machine_id="desktop",
            herdr_pane_id="w1:p1",
        )
    )

    await poller._process_event(
        {
            "event_id": "evt-restored-new",
            "logical_session_id": "sess-1",
            "event_type": "session.restored",
            "payload": {"session_id": "sess-1"},
        }
    )

    poller.forum_service.create.assert_awaited_once()
    kwargs = poller.forum_service.create.await_args.kwargs
    assert kwargs["session_id"] == "sess-1"
    assert kwargs["title"].startswith("demo · desktop ·")
    assert kwargs["intro_text"].startswith("🪟")
    poller.forum_service.send.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_streamed_long_answer_sends_notice_with_link():
    from gateway.topics.store import TopicStore
    from gateway.streaming import DeliveredAnswer

    poller, db = await make_poller()
    store = TopicStore(db)
    poller.topic_store = store
    await store.bind(
        chat_id=-100, thread_id=55, session_id="sess-1", title="topic"
    )
    poller.forum_service = Mock()
    poller.forum_service.finish_working = AsyncMock()
    poller.forum_service.send_answer_link = AsyncMock()
    poller.forum_service.send_rich = AsyncMock()
    poller.stream_manager = Mock()
    poller.stream_manager.was_delivered = Mock(return_value=True)
    poller.stream_manager.delivery_info = Mock(
        return_value=DeliveredAnswer(message_id=777, age_seconds=600.0)
    )

    await poller._handle_chat_message(
        "sess-1",
        {
            "role": "assistant",
            "text": "long answer",
            "runtime_message_id": "msg-1",
        },
    )

    poller.forum_service.send_answer_link.assert_awaited_once_with(
        "sess-1", 777
    )
    poller.forum_service.send_rich.assert_not_awaited()
    await db.close()


@pytest.mark.asyncio
async def test_streamed_fast_answer_skips_notice():
    from gateway.topics.store import TopicStore
    from gateway.streaming import DeliveredAnswer

    poller, db = await make_poller()
    store = TopicStore(db)
    poller.topic_store = store
    await store.bind(
        chat_id=-100, thread_id=55, session_id="sess-1", title="topic"
    )
    poller.forum_service = Mock()
    poller.forum_service.finish_working = AsyncMock()
    poller.forum_service.send_answer_link = AsyncMock()
    poller.stream_manager = Mock()
    poller.stream_manager.was_delivered = Mock(return_value=True)
    poller.stream_manager.delivery_info = Mock(
        return_value=DeliveredAnswer(message_id=777, age_seconds=5.0)
    )

    await poller._handle_chat_message(
        "sess-1",
        {
            "role": "assistant",
            "text": "quick answer",
            "runtime_message_id": "msg-1",
        },
    )

    poller.forum_service.send_answer_link.assert_not_awaited()
    await db.close()
