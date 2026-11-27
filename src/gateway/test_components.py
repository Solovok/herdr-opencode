#!/usr/bin/env python3
"""Test Gateway components without running full bot."""

import asyncio
from pathlib import Path

# Add src to path
import sys
sys.path.insert(0, str(Path(__file__).parent))

from gateway.config import Config
from gateway.logging_setup import setup_logging, get_logger, redact_secrets
from gateway.client import OrchestratorClient
from gateway.db import Database

logger = get_logger(__name__)


async def test_logging():
    """Test logging and secret redaction."""
    print("\n=== Testing Logging ===")

    setup_logging(level="INFO", log_format="console", redact=True)

    # Test secret redaction
    test_cases = [
        "Token: 123456789:FAKE-token-for-redaction-test-000000000000",
        "Authorization: Bearer sk-1234567890abcdef",
        "API_KEY=abc123def456ghi789",
    ]

    for test in test_cases:
        redacted = redact_secrets(test)
        print(f"Original: {test}")
        print(f"Redacted: {redacted}\n")

    logger.info("logging_test_complete")


async def test_database():
    """Test database initialization."""
    print("\n=== Testing Database ===")

    db_path = "/tmp/test_gateway.db"
    db = Database(db_path)

    try:
        await db.create_tables()
        print(f"✅ Database created: {db_path}")

        # Test session
        async for session in db.get_session():
            print(f"✅ Database session works")
            break
    finally:
        await db.close()
        Path(db_path).unlink(missing_ok=True)


async def test_orchestrator_client():
    """Test Orchestrator client."""
    print("\n=== Testing Orchestrator Client ===")

    client = OrchestratorClient(
        api_url="http://localhost:8000",
        timeout=5,
        max_attempts=1,
    )

    try:
        # Test health check
        health = await client.health_check()
        print(f"✅ Orchestrator health: {health}")

        # Test list projects
        projects = await client.list_projects()
        print(f"✅ Projects: {len(projects)} found")

        # Test list machines
        machines = await client.list_machines()
        print(f"✅ Machines: {len(machines)} found")

        # Test list sessions
        sessions = await client.list_sessions()
        print(f"✅ Sessions: {len(sessions)} found")

    except Exception as e:
        print(f"❌ Orchestrator client error: {e}")
    finally:
        await client.close()


async def main():
    """Run all tests."""
    print("🧪 Testing Gateway Components\n")

    await test_logging()
    await test_database()

    # Orchestrator test only if it's running
    try:
        await test_orchestrator_client()
    except Exception as e:
        print(f"⚠️  Orchestrator not running: {e}")

    print("\n✅ All tests complete")


if __name__ == "__main__":
    asyncio.run(main())
