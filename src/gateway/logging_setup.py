"""Logging setup with secret redaction."""

import logging
import re
import sys
from pathlib import Path
from typing import Any

import structlog
from pythonjsonlogger import jsonlogger


# Patterns для редакции секретов
SECRET_PATTERNS = [
    # Telegram bot token
    (re.compile(r'\b\d{8,10}:[A-Za-z0-9_-]{35}\b'), '[BOT_TOKEN]'),
    # Well-known API key prefixes. A generic "long string" rule would also
    # redact event names, session IDs and other useful diagnostics.
    (re.compile(r'\bsk-[A-Za-z0-9_-]{20,}\b'), '[API_KEY]'),
    (re.compile(r'\bghp_[A-Za-z0-9]{30,}\b'), '[API_KEY]'),
    (re.compile(r'\bgithub_pat_[A-Za-z0-9_]{30,}\b'), '[API_KEY]'),
    (re.compile(r'\bAIza[0-9A-Za-z_-]{30,}\b'), '[API_KEY]'),
    (re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{10,}\b'), '[API_KEY]'),
    # Bearer tokens
    (re.compile(r'Bearer\s+[A-Za-z0-9_\-\.]+', re.IGNORECASE), 'Bearer [TOKEN]'),
    # Authorization headers
    (re.compile(r'Authorization:\s*[^\s]+', re.IGNORECASE), 'Authorization: [REDACTED]'),
    # Environment variables (в логах)
    (re.compile(r'(TOKEN|KEY|SECRET|PASSWORD|CREDENTIALS)=[^\s]+', re.IGNORECASE), r'\1=[REDACTED]'),
]


def redact_secrets(message: str) -> str:
    """Redact secrets from message.

    Args:
        message: Message potentially containing secrets

    Returns:
        Message with secrets redacted
    """
    for pattern, replacement in SECRET_PATTERNS:
        message = pattern.sub(replacement, message)
    return message


def redact_event_dict(_: Any, __: Any, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Redact secrets from event dict (structlog processor).

    Args:
        event_dict: Event dictionary

    Returns:
        Event dict with secrets redacted
    """
    # Event names, logger names and level markers are developer-controlled and
    # carry no secrets. Redacting them only hides useful diagnostics.
    skip_keys = {'event', 'logger', 'level', 'timestamp', 'taskName'}

    for key, value in event_dict.items():
        if key in skip_keys:
            continue
        if isinstance(value, str):
            event_dict[key] = redact_secrets(value)

    return event_dict


def setup_logging(level: str = "INFO", log_format: str = "json",
                 log_file: str | None = None, redact: bool = True) -> None:
    """Setup structured logging with optional secret redaction.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        log_format: Format (json or console)
        log_file: Path to log file (optional)
        redact: Enable secret redaction
    """
    # Structlog processors
    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if redact:
        processors.append(redact_event_dict)

    if log_format == "json":
        processors.append(structlog.processors.format_exc_info)
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Standard logging setup
    handlers: list[logging.Handler] = []

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    if log_format == "json":
        console_handler.setFormatter(
            jsonlogger.JsonFormatter('%(asctime)s %(name)s %(levelname)s %(message)s')
        )
    else:
        console_handler.setFormatter(
            logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        )
    handlers.append(console_handler)

    # File handler
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(
            jsonlogger.JsonFormatter('%(asctime)s %(name)s %(levelname)s %(message)s')
        )
        handlers.append(file_handler)

    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper()))

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Add new handlers
    for handler in handlers:
        root_logger.addHandler(handler)

    # Suppress noisy libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get logger instance.

    Args:
        name: Logger name (usually __name__)

    Returns:
        Logger instance
    """
    return structlog.get_logger(name)
