"""Tests for Telegram Gateway."""

import pytest
from unittest.mock import AsyncMock, Mock, patch

from gateway.menu import MenuBuilder, CallbackData, status_icon
from gateway.menu.cards import (
    create_system_status_card,
    create_session_card,
    format_money,
    format_tokens,
    format_percentage,
)
from gateway.client.models import SessionStatus


class TestMenuBuilder:
    """Test MenuBuilder."""

    def test_add_button(self):
        """Test adding buttons."""
        builder = MenuBuilder()
        builder.add_button("Test", "callback_data", "🔹")

        keyboard = builder.build()
        assert len(keyboard.inline_keyboard) == 1
        assert len(keyboard.inline_keyboard[0]) == 1

        button = keyboard.inline_keyboard[0][0]
        assert button.text == "🔹 Test"
        assert button.callback_data == "callback_data"

    def test_add_row(self):
        """Test adding multiple buttons in one row."""
        from gateway.menu import MenuItem

        builder = MenuBuilder()
        builder.add_row(
            MenuItem("A", "callback_a", "🅰️"),
            MenuItem("B", "callback_b", "🅱️"),
        )

        keyboard = builder.build()
        assert len(keyboard.inline_keyboard) == 1
        assert len(keyboard.inline_keyboard[0]) == 2

    def test_navigation_back(self):
        """Test back navigation."""
        builder = MenuBuilder()
        builder.add_navigation(back="menu:main")

        keyboard = builder.build()
        assert len(keyboard.inline_keyboard) == 1

        button = keyboard.inline_keyboard[0][0]
        assert "Назад" in button.text
        assert button.callback_data == "menu:main"

    def test_navigation_home(self):
        """Test home navigation."""
        builder = MenuBuilder()
        builder.add_navigation(home="menu:main")

        keyboard = builder.build()
        button = keyboard.inline_keyboard[0][0]
        assert "Главное меню" in button.text


class TestCallbackData:
    """Test CallbackData encoding/decoding."""

    def test_encode_simple(self):
        """Test simple encoding."""
        data = CallbackData.encode("action", "arg1", "arg2")
        assert data == "action:arg1:arg2"

    def test_encode_no_args(self):
        """Test encoding without args."""
        data = CallbackData.encode("action")
        assert data == "action"

    def test_decode_simple(self):
        """Test simple decoding."""
        action, args = CallbackData.decode("action:arg1:arg2")
        assert action == "action"
        assert args == ["arg1", "arg2"]

    def test_decode_no_args(self):
        """Test decoding without args."""
        action, args = CallbackData.decode("action")
        assert action == "action"
        assert args == []


class TestFormatters:
    """Test formatting functions."""

    def test_format_money(self):
        """Test money formatting."""
        assert format_money(12.345) == "$12.35"
        assert format_money(0.001) == "$0.0010"
        assert format_money(1000.50) == "$1000.50"
        assert format_money(0) == "$0.00"
        assert format_money(None) == "—"

    def test_format_tokens(self):
        """Test token formatting."""
        assert format_tokens(1234) == "1.2K"
        assert format_tokens(1234567) == "1.2M"
        assert format_tokens(999) == "999"

    def test_format_percent(self):
        """Test percentage formatting."""
        assert format_percentage(50, 100) == "50.0%"
        assert format_percentage(12.3, 100) == "12.3%"
        assert format_percentage(100, 100) == "100.0%"
        assert format_percentage(0, 100) == "0.0%"
        assert format_percentage(0, 0) == "0%"


class TestStatusIcon:
    """Test status icon mapping."""

    def test_running_status(self):
        """Test running status icon."""
        status = SessionStatus.RUNNING
        assert status_icon(status) == "🟢"

    def test_paused_status(self):
        """Test paused status icon."""
        status = SessionStatus.PAUSED
        assert status_icon(status) == "⏸"

    def test_failed_status(self):
        """Test failed status icon."""
        status = SessionStatus.FAILED
        assert status_icon(status) == "❌"


@pytest.mark.asyncio
class TestNotifications:
    """Test notification system."""

    async def test_throttling(self):
        """Test notification throttling."""
        from gateway.notifications import NotificationSender
        from gateway.db import Database

        # Mock bot and db
        mock_bot_app = Mock()
        mock_bot_app.bot = AsyncMock()

        db = Database(":memory:")
        await db.create_tables()

        sender = NotificationSender(
            bot_app=mock_bot_app,
            db=db,
            throttle_seconds=60,
        )

        # First notification should not be throttled
        is_throttled = await sender._is_throttled(
            chat_id=123,
            notification_type="test",
            entity_id="entity_1",
        )
        assert is_throttled is False

        # Second immediate notification should be throttled
        is_throttled = await sender._is_throttled(
            chat_id=123,
            notification_type="test",
            entity_id="entity_1",
        )
        assert is_throttled is True

        await db.close()

    async def test_subscription_manager(self):
        """Test subscription management."""
        from gateway.notifications import SubscriptionManager
        from gateway.db import Database

        db = Database(":memory:")
        await db.create_tables()

        manager = SubscriptionManager(db)

        # Subscribe
        await manager.subscribe(123, "budget_alert")

        # Check subscription
        is_subscribed = await manager.is_subscribed(123, "budget_alert")
        assert is_subscribed is True

        # Get subscriptions
        subs = await manager.get_subscriptions(123)
        assert "budget_alert" in subs

        # Unsubscribe
        await manager.unsubscribe(123, "budget_alert")
        is_subscribed = await manager.is_subscribed(123, "budget_alert")
        assert is_subscribed is False

        await db.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_usage_chart_uses_ascii_bars():
    from gateway.client.models import UsageSummaryResponse
    from gateway.menu.cards import create_usage_chart
    from datetime import date

    today = date.today().isoformat()
    summary = UsageSummaryResponse(
        total_cost=1.0,
        total_requests=1,
        by_day={today: {"cost": 1.0, "tokens": 10, "requests": 1}},
    )
    chart = create_usage_chart(summary, days=1)
    assert "ASCII" in chart
    assert "##########" in chart


def test_timezone_preference_roundtrip():
    from gateway.preferences import get_timezone, set_timezone
    from datetime import datetime, timezone

    set_timezone("UTC")
    try:
        assert get_timezone() == "UTC"
        from gateway.menu.cards import format_datetime

        value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        assert format_datetime(value, "%H:%M") == "12:00"
    finally:
        set_timezone("Europe/Moscow")
