"""Runtime user preferences for the gateway UI."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

_timezone_name = "Europe/Moscow"


def set_timezone(name: str) -> None:
    """Set the timezone used when formatting datetimes."""
    global _timezone_name
    ZoneInfo(name)  # validate
    _timezone_name = name


def get_timezone() -> str:
    """Return the configured IANA timezone name."""
    return _timezone_name


def to_local(value: datetime) -> datetime:
    """Convert an aware datetime to the configured timezone."""
    if value.tzinfo is None:
        return value
    return value.astimezone(ZoneInfo(_timezone_name))
