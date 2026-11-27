"""Subscription manager for notifications."""

from typing import List, Set
from sqlalchemy import text

from ..logging_setup import get_logger
from ..db import Database

logger = get_logger(__name__)


class SubscriptionManager:
    """Manage user subscriptions to notifications."""

    def __init__(self, db: Database):
        """Initialize manager.

        Args:
            db: Database instance
        """
        self.db = db

    async def subscribe(
        self,
        chat_id: int,
        notification_type: str,
    ) -> None:
        """Subscribe user to notification type.

        Args:
            chat_id: Telegram chat ID
            notification_type: Notification type
        """
        async with self.db.get_session() as session:
            result = await session.execute(
                text("""
                INSERT OR IGNORE INTO subscriptions (chat_id, notification_type)
                VALUES (:chat_id, :notification_type)
                """),
                {"chat_id": chat_id, "notification_type": notification_type},
            )
            await session.commit()
        logger.info("subscription_added", chat_id=chat_id, type=notification_type)

    async def unsubscribe(
        self,
        chat_id: int,
        notification_type: str,
    ) -> None:
        """Unsubscribe user from notification type.

        Args:
            chat_id: Telegram chat ID
            notification_type: Notification type
        """
        async with self.db.get_session() as session:
            await session.execute(
                text("""
                UPDATE subscriptions SET enabled = 0
                WHERE chat_id = :chat_id AND notification_type = :notification_type
                """),
                {"chat_id": chat_id, "notification_type": notification_type},
            )
            await session.commit()

        logger.info("subscription_disabled", chat_id=chat_id, type=notification_type)

    async def is_subscribed(
        self,
        chat_id: int,
        notification_type: str,
    ) -> bool:
        """Check if user is subscribed.

        Args:
            chat_id: Telegram chat ID
            notification_type: Notification type

        Returns:
            True if subscribed
        """
        async with self.db.get_session() as session:
            result = await session.execute(
                text("""
                SELECT 1 FROM subscriptions
                WHERE chat_id = :chat_id AND notification_type = :notification_type
                  AND enabled = 1
                """),
                {"chat_id": chat_id, "notification_type": notification_type},
            )
            return result.fetchone() is not None

    async def get_subscriptions(
        self,
        chat_id: int,
    ) -> Set[str]:
        """Get all subscriptions for user.

        Args:
            chat_id: Telegram chat ID

        Returns:
            Set of notification types
        """
        async with self.db.get_session() as session:
            result = await session.execute(
                text("""
                SELECT notification_type FROM subscriptions
                WHERE chat_id = :chat_id AND enabled = 1
                """),
                {"chat_id": chat_id},
            )
            return {row[0] for row in result.fetchall()}

    async def get_subscribers(
        self,
        notification_type: str,
    ) -> List[int]:
        """Get all subscribers for notification type.

        Args:
            notification_type: Notification type

        Returns:
            List of chat IDs
        """
        async with self.db.get_session() as session:
            result = await session.execute(
                text("""
                SELECT DISTINCT chat_id FROM subscriptions
                WHERE notification_type = :notification_type AND enabled = 1
                """),
                {"notification_type": notification_type},
            )
            return [row[0] for row in result.fetchall()]

    async def get_all_subscribers(self) -> List[int]:
        """Return all chats with at least one enabled subscription."""
        async with self.db.get_session() as session:
            result = await session.execute(
                text("""
                SELECT DISTINCT chat_id FROM subscriptions
                WHERE enabled = 1
                """)
            )
            return [row[0] for row in result.fetchall()]

    async def subscribe_all(
        self,
        chat_id: int,
    ) -> None:
        """Subscribe user to all notification types.

        Args:
            chat_id: Telegram chat ID
        """
        types = [
            "budget_alert",
            "quota_exhausted",
            "session_waiting",
            "session_completed",
            "session_failed",
            "session_transferred",
        ]

        for notification_type in types:
            await self.subscribe(chat_id, notification_type)

        logger.info("subscribed_to_all", chat_id=chat_id)

    async def unsubscribe_all(
        self,
        chat_id: int,
    ) -> None:
        """Unsubscribe user from all notifications.

        Args:
            chat_id: Telegram chat ID
        """
        async with self.db.get_session() as session:
            await session.execute(
                text("""
                DELETE FROM subscriptions
                WHERE chat_id = :chat_id
                """),
                {"chat_id": chat_id},
            )
            await session.commit()

        logger.info("unsubscribed_from_all", chat_id=chat_id)
