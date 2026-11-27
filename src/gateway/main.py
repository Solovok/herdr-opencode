"""Main entry point for Gateway."""

import uvicorn

from .bot import app
from .config import load_config


def main() -> None:
    """Run Gateway with uvicorn."""
    config = load_config()
    host = "127.0.0.1"
    port = 8443
    if config.telegram.webhook.enabled:
        host = config.telegram.webhook.listen_host or host
        port = config.telegram.webhook.listen_port or port
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
