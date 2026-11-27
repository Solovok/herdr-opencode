"""Watchdog for a stalled Telegram HTTP connection pool.

The Bot API client keeps a finite pool of HTTP connections.  When the proxy
or the upstream network wedges, every pooled connection can stay stuck until
its read timeout; requests queued behind them then fail with ``PoolTimeout``
and the bot goes silent even though the process is still alive.

This watchdog periodically probes the Bot API.  After several consecutive
failures it first tries to rebuild the request objects in place, because a
wedged client can hold connections that never return to its pool.  Only if a
fresh client does not help does it terminate the process so systemd starts a
new one.
"""

import asyncio
import os
import time
from typing import Awaitable, Callable, Optional

from .logging_setup import get_logger

logger = get_logger(__name__)


def _hard_restart() -> None:
    """Exit non-zero so systemd restarts the service with a clean pool."""
    logger.error("telegram_watchdog_hard_restart")
    os._exit(1)


class TelegramWatchdog:
    """Probe the Bot API and recover when it stops answering.

    Recovery is two-stage: ``soft_reset`` swaps the HTTP clients in the live
    process (no downtime), and a hard restart happens only if the fresh
    clients fail as well.
    """

    def __init__(
        self,
        probe: Callable[[], Awaitable[object]],
        *,
        interval: float = 30.0,
        timeout: float = 15.0,
        max_failures: int = 3,
        on_stuck: Callable[[], None] = _hard_restart,
        soft_reset: Optional[Callable[[], Awaitable[None]]] = None,
        soft_grace_failures: int = 2,
    ) -> None:
        self._probe = probe
        self._interval = interval
        self._timeout = timeout
        self._max_failures = max_failures
        self._on_stuck = on_stuck
        self._soft_reset = soft_reset
        self._soft_grace_failures = max(1, soft_grace_failures)
        self._soft_used = False
        self._task: Optional[asyncio.Task] = None
        self._failures = 0
        self._probes = 0
        self._soft_resets = 0
        self._last_ok_at: Optional[float] = None
        self._last_error: Optional[str] = None

    async def start(self) -> None:
        """Start periodic probing (idempotent)."""
        if self._task and not self._task.done():
            return
        self._failures = 0
        self._task = asyncio.create_task(self._run(), name="telegram-watchdog")
        logger.info(
            "telegram_watchdog_started",
            interval=self._interval,
            timeout=self._timeout,
            max_failures=self._max_failures,
            soft_reset=self._soft_reset is not None,
        )

    def stats(self) -> dict:
        """Snapshot for /health: how healthy the Bot API looks right now."""
        return {
            "running": bool(self._task and not self._task.done()),
            "probes": self._probes,
            "consecutive_failures": self._failures,
            "soft_resets": self._soft_resets,
            "last_ok_seconds_ago": (
                None
                if self._last_ok_at is None
                else round(time.monotonic() - self._last_ok_at, 1)
            ),
            "last_error": self._last_error,
        }

    async def stop(self) -> None:
        """Stop periodic probing."""
        if not self._task:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("telegram_watchdog_stopped")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            self._probes += 1
            try:
                await asyncio.wait_for(self._probe(), timeout=self._timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._failures += 1
                self._last_error = str(exc)
                limit = (
                    self._soft_grace_failures
                    if self._soft_used
                    else self._max_failures
                )
                # One slow probe is normal for a proxied Bot API; only a
                # streak deserves a warning in the journal.
                log = logger.info if self._failures == 1 else logger.warning
                log(
                    "telegram_watchdog_probe_failed",
                    failures=self._failures,
                    max_failures=limit,
                    error=str(exc),
                )
                if self._failures >= limit and not await self._recover():
                    return
            else:
                if self._failures:
                    logger.info(
                        "telegram_watchdog_recovered", failures=self._failures
                    )
                self._failures = 0
                self._last_ok_at = time.monotonic()
                # The next stall is a new episode and may try a soft reset again.
                self._soft_used = False

    async def _recover(self) -> bool:
        """Soft-reset the pool once; False means the process must restart."""
        if self._soft_reset is not None and not self._soft_used:
            self._soft_used = True
            self._soft_resets += 1
            logger.warning(
                "telegram_watchdog_soft_reset",
                failures=self._failures,
            )
            try:
                await self._soft_reset()
            except Exception as exc:  # noqa: BLE001 - hard restart still available
                logger.error(
                    "telegram_watchdog_soft_reset_failed", error=str(exc)
                )
            self._failures = 0
            return True

        logger.error("telegram_watchdog_pool_stalled", failures=self._failures)
        self._on_stuck()
        return False


class PendingUpdatesWatchdog:
    """Recover when Telegram queues updates that polling never consumes.

    ``getMe`` can recover while the separate long-poll ``getUpdates`` request
    stays stuck on the proxy.  In that case ``getWebhookInfo`` reports a
    non-zero ``pending_update_count`` even though the process looks healthy.

    A non-zero counter is only trusted while no update handler is running:
    restarting the process mid-handler silently drops the action the user
    just requested.  A handler that stays busy for too long stops shielding
    the process, otherwise a wedged handler would disable recovery forever.
    """

    def __init__(
        self,
        probe: Callable[[], Awaitable[object]],
        *,
        interval: float = 30.0,
        timeout: float = 15.0,
        max_failures: int = 3,
        on_stuck: Callable[[], None] = _hard_restart,
        soft_reset: Optional[Callable[[], Awaitable[None]]] = None,
        soft_grace_failures: int = 2,
        is_busy: Optional[Callable[[], bool]] = None,
        max_busy_checks: int = 6,
    ) -> None:
        self._probe = probe
        self._interval = interval
        self._timeout = timeout
        self._max_failures = max_failures
        self._on_stuck = on_stuck
        self._soft_reset = soft_reset
        self._soft_grace_failures = max(1, soft_grace_failures)
        self._soft_used = False
        self._is_busy = is_busy
        self._max_busy_checks = max(1, max_busy_checks)
        self._busy_checks = 0
        self._task: Optional[asyncio.Task] = None
        self._failures = 0
        self._probes = 0
        self._soft_resets = 0
        self._last_ok_at: Optional[float] = None
        self._last_error: Optional[str] = None
        self._last_pending = 0

    async def start(self) -> None:
        """Start periodic checks (idempotent)."""
        if self._task and not self._task.done():
            return
        self._failures = 0
        self._busy_checks = 0
        self._task = asyncio.create_task(
            self._run(), name="telegram-pending-updates-watchdog"
        )
        logger.info(
            "telegram_pending_updates_watchdog_started",
            interval=self._interval,
            timeout=self._timeout,
            max_failures=self._max_failures,
            soft_reset=self._soft_reset is not None,
            busy_guard=self._is_busy is not None,
        )

    def stats(self) -> dict:
        """Snapshot for /health: is polling keeping up with Telegram?"""
        return {
            "running": bool(self._task and not self._task.done()),
            "probes": self._probes,
            "pending_updates": self._last_pending,
            "consecutive_failures": self._failures,
            "busy_checks": self._busy_checks,
            "soft_resets": self._soft_resets,
            "last_ok_seconds_ago": (
                None
                if self._last_ok_at is None
                else round(time.monotonic() - self._last_ok_at, 1)
            ),
            "last_error": self._last_error,
        }

    async def stop(self) -> None:
        """Stop periodic checks."""
        if not self._task:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("telegram_pending_updates_watchdog_stopped")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            self._probes += 1
            try:
                info = await asyncio.wait_for(self._probe(), timeout=self._timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                # Connectivity failures are handled by TelegramWatchdog.
                self._last_error = str(exc)
                logger.info(
                    "telegram_pending_updates_probe_failed", error=str(exc)
                )
                continue

            self._last_ok_at = time.monotonic()
            pending = int(getattr(info, "pending_update_count", 0) or 0)
            self._last_pending = pending
            if pending > 0:
                if self._is_busy is not None and self._is_busy():
                    self._busy_checks += 1
                    if self._busy_checks <= self._max_busy_checks:
                        logger.info(
                            "telegram_pending_updates_busy",
                            pending=pending,
                            busy_checks=self._busy_checks,
                        )
                        continue
                    logger.warning(
                        "telegram_updates_busy_too_long",
                        pending=pending,
                        busy_checks=self._busy_checks,
                    )
                self._busy_checks = 0
                self._failures += 1
                limit = (
                    self._soft_grace_failures
                    if self._soft_used
                    else self._max_failures
                )
                log = logger.info if self._failures == 1 else logger.warning
                log(
                    "telegram_pending_updates",
                    pending=pending,
                    failures=self._failures,
                    max_failures=limit,
                )
                if self._failures >= limit and not await self._recover(pending):
                    return
            else:
                self._busy_checks = 0
                if self._failures:
                    logger.info(
                        "telegram_pending_updates_cleared",
                        failures=self._failures,
                    )
                self._failures = 0
                # The next stall is a new episode and may try a soft reset again.
                self._soft_used = False

    async def _recover(self, pending: int) -> bool:
        """Soft-reset the pool once; False means the process must restart."""
        if self._soft_reset is not None and not self._soft_used:
            self._soft_used = True
            self._soft_resets += 1
            logger.warning(
                "telegram_pending_updates_soft_reset",
                pending=pending,
                failures=self._failures,
            )
            try:
                await self._soft_reset()
            except Exception as exc:  # noqa: BLE001 - hard restart still available
                logger.error(
                    "telegram_pending_updates_soft_reset_failed", error=str(exc)
                )
            self._failures = 0
            return True

        logger.error(
            "telegram_polling_stalled",
            pending=pending,
            failures=self._failures,
        )
        self._on_stuck()
        return False
