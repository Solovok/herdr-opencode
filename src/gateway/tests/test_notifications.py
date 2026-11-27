"""Tests for the notification sender."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gateway.client.models import SessionResponse, SessionStatus
from gateway.db import Database
from gateway.notifications import NotificationSender


@pytest.fixture
async def db():
    database = Database(":memory:")
    await database.create_tables()
    yield database
    await database.close()


@pytest.fixture
def bot_app():
    app = Mock()
    app.bot = AsyncMock()
    return app


def make_session(status=SessionStatus.RUNNING):
    return SessionResponse(
        id="sess-1",
        project_id="proj-1",
        status=status,
        owner_machine_id="laptop",
        lease_epoch=1,
        created_at="2026-10-26T00:00:00+00:00",
    )


@pytest.mark.asyncio
class TestNotificationSender:
    async def test_permission_request_has_action_buttons(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        await sender.send_permission_request(
            chat_id=123,
            session=make_session(SessionStatus.WAITING_PERMISSION),
            permission_id="per_1",
            action="shell",
            resources=["echo hi"],
            expires_in=300,
        )
        bot_app.bot.send_message.assert_awaited_once()
        kwargs = bot_app.bot.send_message.await_args.kwargs
        assert kwargs["chat_id"] == 123
        assert "shell" in kwargs["text"]
        assert "per_1" in kwargs["text"]
        callbacks = [
            button.callback_data
            for row in kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        assert "perm:approve:per_1" in callbacks
        assert "perm:deny:per_1" in callbacks

    async def test_permission_message_id_is_stored(self, bot_app, db):
        bot_app.bot.send_message.return_value = SimpleNamespace(message_id=55)
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)

        await sender.send_permission_request(
            chat_id=123,
            session=make_session(SessionStatus.WAITING_PERMISSION),
            permission_id="per_1",
            action="shell",
            resources=["echo hi"],
        )

        records = await sender.interactive_store.list_pending(
            "permission", "per_1"
        )
        assert [(record.chat_id, record.message_id) for record in records] == [
            (123, 55)
        ]

    async def test_form_notification_contains_instruction(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        await sender.send_form_request(
            chat_id=123,
            session=make_session(SessionStatus.WAITING_USER),
            form={
                "form_id": "form_1",
                "title": "Choose target",
                "fields": [
                    {
                        "key": "answer",
                        "type": "string",
                        "custom": True,
                        "options": [
                            {"value": "a", "label": "Option A"},
                            {"value": "b", "label": "Option B"},
                        ],
                    }
                ],
            },
        )
        text = bot_app.bot.send_message.await_args.kwargs["text"]
        assert "Choose target" in text
        assert "Варианты:" in text
        assert "*Option A*" in text
        assert "Свой ответ" in text
        markup = bot_app.bot.send_message.await_args.kwargs["reply_markup"]
        buttons = [button for row in markup.inline_keyboard for button in row]
        assert any("Option A" in button.text for button in buttons)
        assert any(button.callback_data == "form:text:form_1:0" for button in buttons)
        assert buttons[-1].callback_data == "form:text:form_1:0"

    async def test_budget_threshold(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        await sender.send_budget_threshold(
            chat_id=123,
            payload={
                "budget_id": "budget-1",
                "budget_name": "Monthly",
                "threshold": "hard",
                "spent_amount": 9.5,
                "limit_amount": 10.0,
                "percent_used": 95,
            },
        )
        text = bot_app.bot.send_message.await_args.kwargs["text"]
        assert "Monthly" in text
        assert "95" in text

    async def test_quota_exhausted(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        await sender.send_quota_exhausted(
            chat_id=123, session=make_session(), account_id="acc-1"
        )
        text = bot_app.bot.send_message.await_args.kwargs["text"]
        assert "acc-1" in text
        assert "квот" in text.lower()

    async def test_transferred(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        await sender.send_session_transferred(
            chat_id=123,
            session=make_session(),
            from_machine="laptop",
            to_machine="desktop",
        )
        text = bot_app.bot.send_message.await_args.kwargs["text"]
        assert "laptop" in text
        assert "desktop" in text

    async def test_throttling(self, bot_app, db):
        sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
        assert await sender._is_throttled(123, "test", "entity") is False
        assert await sender._is_throttled(123, "test", "entity") is True


@pytest.mark.asyncio
class TestSubscriptions:
    async def test_subscribe_all_enables_default_types(self, db):
        from gateway.notifications import SubscriptionManager

        manager = SubscriptionManager(db)
        await manager.subscribe_all(123)

        for notification_type in (
            "budget_alert",
            "quota_exhausted",
            "session_waiting",
            "session_completed",
            "session_failed",
            "session_transferred",
        ):
            assert 123 in await manager.get_subscribers(notification_type)

    async def test_existing_disabled_subscription_is_not_re_enabled(self, db):
        from gateway.notifications import SubscriptionManager

        manager = SubscriptionManager(db)
        await manager.subscribe(123, "session_waiting")
        await manager.unsubscribe(123, "session_waiting")
        await manager.subscribe_all(123)

        # subscribe_all must not overwrite an explicit opt-out.
        assert 123 not in await manager.get_subscribers("session_waiting")
        assert 123 in await manager.get_subscribers("budget_alert")


@pytest.mark.asyncio
async def test_send_snapshot(bot_app, db):
    sender = NotificationSender(bot_app=bot_app, db=db, throttle_seconds=60)
    await sender.send_snapshot(
        123,
        {
            "sessions": [
                {"id": "sess-1", "status": "running", "project_id": "proj-1"}
            ],
            "permissions": [],
        },
    )
    text = bot_app.bot.send_message.await_args.kwargs["text"]
    assert "Состояние после переподключения" in text
    assert "sess-1" in text or "sess\\-1" in text
