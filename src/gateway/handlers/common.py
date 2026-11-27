"""Shared helpers for command and callback handlers."""

from datetime import datetime
from functools import wraps
from typing import Optional

from telegram import Update
from telegram.error import BadRequest

from ..db.models import AuditLog
from ..markdown import render_v2, to_plain
from ..utils.rate_limit import RateLimiter

_rate_limiter: Optional[RateLimiter] = None


def _is_parse_error(exc: BadRequest) -> bool:
    message = str(exc).lower()
    return "parse entities" in message or "can't find end" in message


def _is_not_modified(exc: BadRequest) -> bool:
    return "message is not modified" in str(exc).lower()


async def safe_reply_text(message, text: str, **kwargs):
    """Reply with MarkdownV2, falling back to plain text on parse errors."""
    kwargs["parse_mode"] = "MarkdownV2"
    try:
        return await message.reply_text(render_v2(text), **kwargs)
    except BadRequest as exc:
        if not _is_parse_error(exc):
            raise
        kwargs.pop("parse_mode", None)
        return await message.reply_text(to_plain(text), **kwargs)


async def safe_answer(query, text: Optional[str] = None, show_alert: bool = False):
    """Acknowledge a callback query, ignoring expired/invalid query IDs.

    Telegram invalidates callback answer tokens quickly.  The action itself
    must still be executed even if acknowledging the button is too late.
    """
    try:
        return await query.answer(text=text, show_alert=show_alert)
    except Exception:
        return None


async def safe_edit_text(query, text: str, **kwargs):
    """Edit a message with MarkdownV2, falling back to plain text."""
    kwargs["parse_mode"] = "MarkdownV2"
    try:
        return await query.edit_message_text(render_v2(text), **kwargs)
    except BadRequest as exc:
        if _is_not_modified(exc):
            return None
        if not _is_parse_error(exc):
            raise
        kwargs.pop("parse_mode", None)
        try:
            return await query.edit_message_text(to_plain(text), **kwargs)
        except BadRequest as fallback_exc:
            if _is_not_modified(fallback_exc):
                return None
            raise


def audited(command: str):
    """Wrap a command handler and record its outcome in the audit log."""

    def decorator(func):
        @wraps(func)
        async def wrapper(update, context):
            session_id = context.args[0] if getattr(context, "args", None) else None
            try:
                result = await func(update, context)
            except Exception as exc:
                await audit_command(
                    update, command, result="error", session_id=session_id, error=str(exc)
                )
                raise
            await audit_command(update, command, session_id=session_id)
            return result

        return wrapper

    return decorator


def get_rate_limiter() -> RateLimiter:
    """Return the process-wide rate limiter."""
    global _rate_limiter
    if _rate_limiter is None:
        from ..bot import get_config

        config = get_config().telegram.rate_limit
        _rate_limiter = RateLimiter(
            requests_per_minute=config.requests_per_minute, burst=config.burst
        )
    return _rate_limiter


def authorized(update: Update) -> bool:
    """Check user and chat allowlists."""
    from ..bot import get_config

    config = get_config()
    user = update.effective_user
    if user is None or user.id not in config.telegram.whitelist_user_ids:
        return False
    if config.telegram.whitelist_chat_ids:
        chat = update.effective_chat
        if chat is None or chat.id not in config.telegram.whitelist_chat_ids:
            return False
    return True


def rate_limited(update: Update) -> bool:
    """Return True when the user exceeded the configured rate."""
    user = update.effective_user
    if user is None:
        return True
    return not get_rate_limiter().allow(user.id)


async def audit_command(
    update: Update,
    command: str,
    *,
    action: Optional[str] = None,
    result: str = "success",
    session_id: Optional[str] = None,
    error: Optional[str] = None,
) -> None:
    """Audit a command handler without repeating user extraction."""
    user = update.effective_user
    if user is None:
        return
    await write_audit(
        user_id=user.id,
        username=user.username,
        command=command,
        action=action or command,
        result=result,
        session_id=session_id,
        error=error,
    )


async def write_audit(
    *,
    user_id: int,
    username: Optional[str],
    command: str,
    action: str,
    result: str,
    session_id: Optional[str] = None,
    error: Optional[str] = None,
) -> None:
    """Persist an audit record for a gateway action."""
    from ..bot import get_db

    db = get_db()
    async with db.get_session() as session:
        session.add(
            AuditLog(
                user_id=user_id,
                username=username,
                command=command,
                session_id=session_id,
                action=action,
                result=result,
                error_message=error,
            )
        )
        await session.commit()
