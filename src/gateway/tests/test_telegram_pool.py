"""Tests for Telegram connection pool isolation and the pool watchdog."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from telegram.error import TimedOut
from telegram.request import HTTPXRequest

from gateway.bot import (
    API_POOL_SIZE,
    POOL_TIMEOUT,
    UPDATES_POOL_SIZE,
    UPDATES_READ_TIMEOUT,
    UpdateActivity,
    build_telegram_requests,
    initialize_bot_with_retry,
    swap_telegram_requests,
    track_update_activity,
)
from gateway.config import Config, TelegramConfig
from gateway.watchdog import PendingUpdatesWatchdog, TelegramWatchdog


def _config(proxy: str = "http://127.0.0.1:3128") -> Config:
    return Config(telegram=TelegramConfig(bot_token="123456:ABC", proxy=proxy))


def test_build_telegram_requests_uses_separate_pools():
    """Sending and long polling must not share one exhausted connection pool."""
    api_request, updates_request = build_telegram_requests(_config())

    assert api_request is not updates_request
    assert api_request._client_kwargs["limits"].max_connections == API_POOL_SIZE
    assert updates_request._client_kwargs["limits"].max_connections == UPDATES_POOL_SIZE
    assert api_request._client_kwargs["timeout"].pool == POOL_TIMEOUT
    assert updates_request._client_kwargs["timeout"].read == UPDATES_READ_TIMEOUT
    assert str(api_request._client_kwargs["proxy"]) == "http://127.0.0.1:3128"
    assert str(updates_request._client_kwargs["proxy"]) == "http://127.0.0.1:3128"


@pytest.mark.asyncio
async def test_initialize_retries_until_telegram_is_reachable():
    """A proxy outage after reboot must not turn into a restart loop."""
    attempts = 0

    class FakeApplication:
        async def initialize(self):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise TimedOut("proxy is still down")

    await initialize_bot_with_retry(
        FakeApplication(), initial_delay=0.01, max_delay=0.01
    )

    assert attempts == 3


@pytest.mark.asyncio
async def test_initialize_swaps_request_pools_after_pool_timeout():
    """A wedged HTTPX pool must be replaced, not retried forever."""
    attempts = 0
    shutdown = AsyncMock()

    class FakeApplication:
        bot = SimpleNamespace(
            _request=(SimpleNamespace(shutdown=shutdown), SimpleNamespace(shutdown=shutdown))
        )

        async def initialize(self):
            nonlocal attempts
            attempts += 1
            if attempts < 2:
                raise TimedOut("Pool timeout: all connections occupied")

    application = FakeApplication()
    await initialize_bot_with_retry(
        application, config=_config(), initial_delay=0.01, max_delay=0.01
    )

    assert attempts == 2
    assert shutdown.await_count == 2
    updates_request, api_request = application.bot._request
    assert isinstance(updates_request, HTTPXRequest)
    assert isinstance(api_request, HTTPXRequest)


@pytest.mark.asyncio
async def test_swap_telegram_requests_keeps_updates_pool_first():
    """Bot._request is (getUpdates, Bot API); the swap must preserve it."""
    bot = SimpleNamespace(
        _request=(
            SimpleNamespace(shutdown=AsyncMock()),
            SimpleNamespace(shutdown=AsyncMock()),
        )
    )
    application = SimpleNamespace(bot=bot)

    await swap_telegram_requests(application, _config())

    updates_request, api_request = bot._request
    assert updates_request._client_kwargs["limits"].max_connections == UPDATES_POOL_SIZE
    assert api_request._client_kwargs["limits"].max_connections == API_POOL_SIZE


@pytest.mark.asyncio
async def test_track_update_activity_marks_handler_as_busy():
    activity = UpdateActivity()
    seen = []

    async def process_update(update):
        seen.append(activity.busy())

    application = SimpleNamespace(process_update=process_update)
    track_update_activity(application, activity)

    assert not activity.busy()
    await application.process_update({"update_id": 1})

    assert seen == [True]
    assert not activity.busy()


@pytest.mark.asyncio
async def test_track_update_activity_releases_on_error():
    activity = UpdateActivity()

    async def process_update(update):
        raise RuntimeError("handler failed")

    application = SimpleNamespace(process_update=process_update)
    track_update_activity(application, activity)

    with pytest.raises(RuntimeError):
        await application.process_update({"update_id": 1})

    assert not activity.busy()


@pytest.mark.asyncio
async def test_watchdog_restarts_after_consecutive_failures():
    calls = 0
    stuck = asyncio.Event()

    async def probe():
        nonlocal calls
        calls += 1
        raise RuntimeError("Pool timeout")

    watchdog = TelegramWatchdog(
        probe, interval=0.01, timeout=0.05, max_failures=3, on_stuck=stuck.set
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()

    assert calls == 3


@pytest.mark.asyncio
async def test_watchdog_counts_probe_timeouts_as_failures():
    calls = 0
    stuck = asyncio.Event()

    async def probe():
        nonlocal calls
        calls += 1
        await asyncio.sleep(1)

    watchdog = TelegramWatchdog(
        probe, interval=0.01, timeout=0.01, max_failures=2, on_stuck=stuck.set
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()

    assert calls == 2


class FakeWebhookInfo:
    def __init__(self, pending: int):
        self.pending_update_count = pending


@pytest.mark.asyncio
async def test_pending_updates_watchdog_restarts_when_queue_stalls():
    calls = 0
    stuck = asyncio.Event()

    async def probe():
        nonlocal calls
        calls += 1
        return FakeWebhookInfo(2)

    watchdog = PendingUpdatesWatchdog(
        probe, interval=0.01, timeout=0.05, max_failures=3, on_stuck=stuck.set
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()

    assert calls == 3


@pytest.mark.asyncio
async def test_pending_updates_watchdog_ignores_transient_queue():
    pending = [2, 2, 0, 2, 2, 0, 0]
    calls = 0
    finished = asyncio.Event()
    stuck = asyncio.Event()

    async def probe():
        nonlocal calls
        index = calls
        calls += 1
        if index >= len(pending):
            finished.set()
            return FakeWebhookInfo(0)
        return FakeWebhookInfo(pending[index])

    watchdog = PendingUpdatesWatchdog(
        probe, interval=0.01, timeout=0.05, max_failures=3, on_stuck=stuck.set
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(finished.wait(), 2)
        await asyncio.sleep(0.05)
    finally:
        await watchdog.stop()

    assert not stuck.is_set()


@pytest.mark.asyncio
async def test_watchdog_ignores_isolated_failures():
    """A success resets the failure counter, so two small hiccups are fine."""
    outcomes = [RuntimeError, RuntimeError, None, RuntimeError, RuntimeError]
    calls = 0
    finished = asyncio.Event()
    stuck = asyncio.Event()

    async def probe():
        nonlocal calls
        index = calls
        calls += 1
        if index >= len(outcomes):
            finished.set()
            return object()
        outcome = outcomes[index]
        if outcome is not None:
            raise outcome("temporary")
        return object()

    watchdog = TelegramWatchdog(
        probe, interval=0.01, timeout=0.05, max_failures=3, on_stuck=stuck.set
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(finished.wait(), 2)
        await asyncio.sleep(0.05)
    finally:
        await watchdog.stop()

    assert calls > len(outcomes)
    assert not stuck.is_set()


@pytest.mark.asyncio
async def test_watchdog_soft_resets_before_hard_restart():
    """A wedged pool is rebuilt in place; killing the process is the last resort."""
    soft = AsyncMock()
    stuck = asyncio.Event()
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        raise RuntimeError("Pool timeout")

    watchdog = TelegramWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=2,
        soft_reset=soft,
        soft_grace_failures=2,
        on_stuck=stuck.set,
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()

    assert soft.await_count == 1
    assert calls == 4


@pytest.mark.asyncio
async def test_watchdog_soft_reset_avoids_restart_when_probe_recovers():
    soft = AsyncMock()
    stuck = asyncio.Event()
    finished = asyncio.Event()
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        if calls <= 2:
            raise RuntimeError("Pool timeout")
        if calls >= 6:
            finished.set()
        return object()

    watchdog = TelegramWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=2,
        soft_reset=soft,
        on_stuck=stuck.set,
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(finished.wait(), 2)
    finally:
        await watchdog.stop()

    assert soft.await_count == 1
    assert not stuck.is_set()


@pytest.mark.asyncio
async def test_pending_updates_watchdog_soft_resets_before_restart():
    soft = AsyncMock()
    stuck = asyncio.Event()

    async def probe():
        return FakeWebhookInfo(1)

    watchdog = PendingUpdatesWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=2,
        soft_reset=soft,
        soft_grace_failures=2,
        on_stuck=stuck.set,
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()

    assert soft.await_count == 1


@pytest.mark.asyncio
async def test_pending_updates_watchdog_waits_for_running_handler():
    """A busy handler must finish before the process is restarted."""
    stuck = asyncio.Event()
    busy = True
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        return FakeWebhookInfo(1)

    watchdog = PendingUpdatesWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=1,
        is_busy=lambda: busy,
        max_busy_checks=100,
        on_stuck=stuck.set,
    )
    await watchdog.start()
    try:
        await asyncio.sleep(0.1)
        assert calls > 3
        assert not stuck.is_set()

        busy = False
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()


@pytest.mark.asyncio
async def test_pending_updates_watchdog_restarts_when_handler_never_finishes():
    stuck = asyncio.Event()

    async def probe():
        return FakeWebhookInfo(1)

    watchdog = PendingUpdatesWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=1,
        is_busy=lambda: True,
        max_busy_checks=2,
        on_stuck=stuck.set,
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(stuck.wait(), 2)
    finally:
        await watchdog.stop()


@pytest.mark.asyncio
async def test_isolated_probe_failure_is_logged_as_info(monkeypatch):
    """A single slow probe is normal for a proxied Bot API; keep the journal quiet."""
    import gateway.watchdog as watchdog_module

    fake_logger = Mock()
    monkeypatch.setattr(watchdog_module, "logger", fake_logger)

    outcomes = [RuntimeError, None, RuntimeError, None]
    done = asyncio.Event()
    calls = 0

    async def probe():
        nonlocal calls
        index = calls
        calls += 1
        if index >= len(outcomes):
            done.set()
            return object()
        outcome = outcomes[index]
        if outcome is not None:
            raise outcome("slow probe")
        return object()

    watchdog = TelegramWatchdog(
        probe,
        interval=0.01,
        timeout=0.05,
        max_failures=3,
        on_stuck=lambda: None,
    )
    await watchdog.start()
    try:
        await asyncio.wait_for(done.wait(), 2)
    finally:
        await watchdog.stop()

    assert fake_logger.info.called
    assert not fake_logger.warning.called


@pytest.mark.asyncio
async def test_watchdog_stats_describe_probe_health():
    async def probe():
        return object()

    watchdog = TelegramWatchdog(
        probe, interval=0.01, timeout=0.05, max_failures=3, on_stuck=lambda: None
    )
    stats = watchdog.stats()
    assert stats["running"] is False
    assert stats["probes"] == 0
    assert stats["consecutive_failures"] == 0
    assert stats["last_ok_seconds_ago"] is None

    await watchdog.start()
    try:
        await asyncio.sleep(0.05)
    finally:
        await watchdog.stop()

    stats = watchdog.stats()
    assert stats["running"] is False
    assert stats["probes"] > 0
    assert stats["consecutive_failures"] == 0
    assert stats["last_ok_seconds_ago"] is not None


@pytest.mark.asyncio
async def test_health_reports_watchdog_stats(monkeypatch):
    import gateway.bot as bot_module

    watchdog = TelegramWatchdog(
        AsyncMock(), interval=30.0, timeout=15.0, on_stuck=lambda: None
    )
    monkeypatch.setattr(bot_module, "telegram_watchdog", watchdog)
    monkeypatch.setattr(bot_module, "pending_updates_watchdog", None)

    payload = await bot_module.health()

    assert payload["status"] == "ok"
    assert payload["telegram_watchdog"]["running"] is False
    assert "pending_updates_watchdog" not in payload
