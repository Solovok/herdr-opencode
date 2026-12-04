"""Database setup for Gateway state."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all models."""
    pass


# Import models to register them with Base.metadata
from .models import (  # noqa: E402
    UserState,
    NotificationSubscription,
    EventCursor,
    ProcessedEvent,
    ProcessedUpdate,
    NotificationThrottle,
    AuditLog,
    SessionTopic,
    SuppressedSession,
    TopicState,
    TopicStatus,
    InteractiveMessage,
    VoiceMessage,
)


class Database:
    """Database connection manager."""

    def __init__(self, db_path: str):
        """Initialize database.

        Args:
            db_path: Path to SQLite database
        """
        # Expand ~ and ensure directory exists
        db_file = Path(db_path).expanduser()

        # For :memory: databases, use shared cache
        if db_path == ":memory:":
            db_url = "sqlite+aiosqlite:///:memory:?cache=shared"
        else:
            db_file.parent.mkdir(parents=True, exist_ok=True)
            db_url = f"sqlite+aiosqlite:///{db_file}"

        # Create async engine
        self.engine = create_async_engine(
            db_url,
            echo=False,
            future=True,
            connect_args={"check_same_thread": False, "uri": True} if db_path == ":memory:" else {},
        )

        self.async_session = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def create_tables(self) -> None:
        """Create all tables and required indexes."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Older state databases may contain duplicate subscriptions.
            await conn.exec_driver_sql("""
                DELETE FROM subscriptions
                WHERE id NOT IN (
                    SELECT MIN(id) FROM subscriptions
                    GROUP BY chat_id, notification_type
                )
            """)
            await conn.exec_driver_sql("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_subscription_chat_type
                ON subscriptions(chat_id, notification_type)
            """)

    @asynccontextmanager
    async def get_session(self) -> AsyncGenerator[AsyncSession, None]:
        """Get database session.

        Yields:
            Database session
        """
        async with self.async_session() as session:
            yield session

    async def close(self) -> None:
        """Close database connection."""
        await self.engine.dispose()


# Global database instance (will be initialized in main.py)
db: Database | None = None


def get_db() -> Database:
    """Get database instance.

    Returns:
        Database instance

    Raises:
        RuntimeError: If database not initialized
    """
    if db is None:
        raise RuntimeError("Database not initialized")
    return db
