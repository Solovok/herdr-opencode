import structlog
import sys
import logging
from app.core.config import settings


def setup_logging():
    """Configure structured logging with secret redaction."""

    # Map string level to logging constant
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            _redact_secrets,
            structlog.dev.ConsoleRenderer() if sys.stderr.isatty()
            else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def _redact_secrets(logger, method_name, event_dict):
    """Redact sensitive fields from logs."""
    sensitive_keys = {
        "password", "token", "api_key", "secret", "credential",
        "authorization", "auth", "key", "apikey"
    }

    for key in list(event_dict.keys()):
        if any(sensitive in key.lower() for sensitive in sensitive_keys):
            event_dict[key] = "***REDACTED***"

    # Redact in string values
    event = event_dict.get("event", "")
    if isinstance(event, str):
        for word in ["Bearer ", "token=", "key=", "password="]:
            if word in event:
                event_dict["event"] = event.split(word)[0] + word + "***REDACTED***"

    return event_dict


def get_logger(name: str):
    """Get a logger for the given module."""
    return structlog.get_logger(name)
