#!/usr/bin/env python3
"""Seed providers and backends into the database."""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session
from app.db.session import SessionLocal
from app.models.providers import Provider, Backend, BackendType
from app.core.logging import get_logger

logger = get_logger(__name__)


def seed_anthropic(db: Session):
    """Seed Anthropic provider and backends."""
    provider = Provider(
        id="anthropic",
        name="anthropic",
        display_name="Anthropic",
        auth_method="api_key",
        base_url="https://api.anthropic.com",
        docs_url="https://docs.anthropic.com",
    )

    # Check if already exists
    existing = db.query(Provider).filter(Provider.id == provider.id).first()
    if existing:
        logger.info("provider_exists", provider_id=provider.id)
        return existing

    db.add(provider)
    db.flush()

    # API Backend
    api_backend = Backend(
        id="anthropic_api",
        provider_id="anthropic",
        backend_type=BackendType.API,
        name="Anthropic API",
        description="Direct API access to Anthropic's Claude models",
        supports_streaming=True,
        supports_tools=True,
        supports_vision=True,
        config={
            "default_model": "claude-3-5-sonnet-20241022",
            "api_version": "2023-06-01",
        }
    )
    db.add(api_backend)

    # CLI Backend (via Anthropic subscription)
    cli_backend = Backend(
        id="anthropic_cli",
        provider_id="anthropic",
        backend_type=BackendType.SUBSCRIPTION_CLI,
        name="Claude Code CLI",
        description="Access via claude CLI subscription",
        supports_streaming=True,
        supports_tools=True,
        supports_vision=True,
        config={
            "requires_cli_auth": True,
            "cli_command": "claude",
        }
    )
    db.add(cli_backend)

    logger.info("provider_seeded", provider_id=provider.id)
    return provider


def seed_openai(db: Session):
    """Seed OpenAI provider and backends."""
    provider = Provider(
        id="openai",
        name="openai",
        display_name="OpenAI",
        auth_method="api_key",
        base_url="https://api.openai.com/v1",
        docs_url="https://platform.openai.com/docs",
    )

    # Check if already exists
    existing = db.query(Provider).filter(Provider.id == provider.id).first()
    if existing:
        logger.info("provider_exists", provider_id=provider.id)
        return existing

    db.add(provider)
    db.flush()

    # API Backend
    api_backend = Backend(
        id="openai_api",
        provider_id="openai",
        backend_type=BackendType.API,
        name="OpenAI API",
        description="Direct API access to OpenAI models",
        supports_streaming=True,
        supports_tools=True,
        supports_vision=True,
        config={
            "default_model": "gpt-4o",
            "api_version": "v1",
        }
    )
    db.add(api_backend)

    logger.info("provider_seeded", provider_id=provider.id)
    return provider


def seed_google(db: Session):
    """Seed Google (Gemini) provider and backends."""
    provider = Provider(
        id="google",
        name="google",
        display_name="Google Gemini",
        auth_method="api_key",
        base_url="https://generativelanguage.googleapis.com",
        docs_url="https://ai.google.dev/docs",
    )

    # Check if already exists
    existing = db.query(Provider).filter(Provider.id == provider.id).first()
    if existing:
        logger.info("provider_exists", provider_id=provider.id)
        return existing

    db.add(provider)
    db.flush()

    # API Backend
    api_backend = Backend(
        id="google_api",
        provider_id="google",
        backend_type=BackendType.API,
        name="Google Gemini API",
        description="Direct API access to Google Gemini models",
        supports_streaming=True,
        supports_tools=True,
        supports_vision=True,
        config={
            "default_model": "gemini-2.0-flash-exp",
            "api_version": "v1beta",
        }
    )
    db.add(api_backend)

    logger.info("provider_seeded", provider_id=provider.id)
    return provider


def main():
    """Seed all providers."""
    db = SessionLocal()

    try:
        logger.info("seed_start")

        seed_anthropic(db)
        seed_openai(db)
        seed_google(db)

        db.commit()
        logger.info("seed_complete")

    except Exception as e:
        logger.error("seed_failed", error=str(e))
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    main()
