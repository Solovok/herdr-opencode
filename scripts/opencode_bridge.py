#!/usr/bin/env python3
"""Expose the local OpenCode HTTP API on the Tailscale interface.

OpenCode's background server binds to 127.0.0.1. The orchestrator runs on a
different machine and needs to reach it over Tailscale. This is a small TCP
forwarder; OpenCode itself still enforces HTTP Basic authentication.

Usage:
    OPENCODE_BIND_HOST=100.x.y.z OPENCODE_PORT=49374 python scripts/opencode_bridge.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys

LOG = logging.getLogger("opencode-bridge")


def detect_tailscale_ip() -> str:
    result = subprocess.run(
        ["tailscale", "ip", "-4"], capture_output=True, text=True, check=True
    )
    return result.stdout.strip().splitlines()[0]


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001 - closing a broken socket may fail
            pass


async def handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    upstream_host: str,
    upstream_port: int,
) -> None:
    peer = client_writer.get_extra_info("peername")
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection(
            upstream_host, upstream_port
        )
    except OSError as exc:
        LOG.warning("upstream_unavailable peer=%s error=%s", peer, exc)
        client_writer.close()
        return

    LOG.debug("connection_open peer=%s", peer)
    await asyncio.gather(
        pipe(client_reader, upstream_writer),
        pipe(upstream_reader, client_writer),
    )
    LOG.debug("connection_closed peer=%s", peer)


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )

    bind_host = os.getenv("OPENCODE_BIND_HOST") or detect_tailscale_ip()
    bind_port = int(os.getenv("OPENCODE_BIND_PORT", "49374"))
    upstream_host = os.getenv("OPENCODE_UPSTREAM_HOST", "127.0.0.1")
    upstream_port = int(os.getenv("OPENCODE_UPSTREAM_PORT", "49374"))

    server = await asyncio.start_server(
        lambda r, w: handle_client(r, w, upstream_host, upstream_port),
        host=bind_host,
        port=bind_port,
    )
    LOG.info(
        "bridge_listening bind=%s:%s upstream=%s:%s",
        bind_host,
        bind_port,
        upstream_host,
        upstream_port,
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # noqa: BLE001
        LOG.error("bridge_failed error=%s", exc)
        sys.exit(1)
