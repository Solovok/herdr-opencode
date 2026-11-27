"""Rich Telegram messages for long model answers.

Telegram's rich messages accept up to 32k characters and up to 500 blocks.
They support headings, lists, tables, code fences, links, quotes, details and
spoilers, so they fit agent answers much better than MarkdownV2.

The helper keeps the existing MarkdownV2 sender as a fallback: if the Bot API
does not know ``sendRichMessage`` or rejects the payload, the answer is sent as
plain MarkdownV2 / text instead.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Optional

from telegram import Bot
from telegram.error import BadRequest, RetryAfter, TelegramError

from .markdown import render_v2, to_plain

logger = logging.getLogger(__name__)

MAX_RICH_CHARS = 30_000
MAX_RICH_BLOCKS = 450
MAX_PLAIN_CHARS = 3_500

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")


def _normalize(text: str) -> str:
    return str(text).replace("\r\n", "\n").replace("\r", "\n").strip()


def _fence_closed(line: str, marker: str) -> bool:
    value = line.strip()
    if not value or value[0] != marker[0] or len(value) < len(marker):
        return False
    return all(char == marker[0] for char in value)


_INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1", re.S)
_DANGEROUS_TAG_RE = re.compile(
    r"(?is)</?(?:script|style|iframe|tg-button-row|tg-button)\b[^>]*>"
)


def _strip_unsafe_html(segment: str) -> str:
    """Remove actionable tags while preserving inline code examples."""
    protected: list[str] = []

    def protect(match: re.Match[str]) -> str:
        protected.append(match.group(0))
        return f"\x00INLINE{len(protected) - 1}\x00"

    text = _INLINE_CODE_RE.sub(protect, segment)
    text = _DANGEROUS_TAG_RE.sub("", text)
    for index, value in enumerate(protected):
        text = text.replace(f"\x00INLINE{index}\x00", value)
    return text


def sanitize_rich_markdown(text: str) -> str:
    """Drop unsafe HTML outside code blocks and inline code spans."""
    text = _normalize(text)
    out: list[str] = []
    text_buffer: list[str] = []
    code_buffer: Optional[list[str]] = None
    indented_buffer: list[str] = []
    fence: Optional[str] = None

    def flush_text() -> None:
        nonlocal text_buffer
        if text_buffer:
            out.append(_strip_unsafe_html("\n".join(text_buffer)))
            text_buffer = []

    def flush_indented() -> None:
        nonlocal indented_buffer
        if indented_buffer:
            out.append("\n".join(indented_buffer))
            indented_buffer = []

    for line in text.split("\n"):
        if code_buffer is not None:
            code_buffer.append(line)
            if _fence_closed(line, fence or ""):
                out.append("\n".join(code_buffer))
                code_buffer = None
                fence = None
            continue

        match = _FENCE_RE.match(line)
        if match:
            flush_text()
            flush_indented()
            fence = match.group(1)
            code_buffer = [line]
            continue

        if line.startswith(("    ", "\t")) and line.strip():
            flush_text()
            indented_buffer.append(line)
            continue

        flush_indented()
        text_buffer.append(line)

    if code_buffer is not None:
        out.append("\n".join(code_buffer))
    flush_indented()
    flush_text()
    return "\n".join(out).strip()


def _split_blocks(text: str) -> list[str]:
    """Split on blank lines, but keep fenced code blocks together."""
    blocks: list[str] = []
    buffer: list[str] = []
    fence: Optional[str] = None

    for line in text.split("\n"):
        if fence is not None:
            buffer.append(line)
            if _fence_closed(line, fence):
                blocks.append("\n".join(buffer))
                buffer = []
                fence = None
            continue

        match = _FENCE_RE.match(line)
        if match:
            if buffer:
                blocks.append("\n".join(buffer))
                buffer = []
            fence = match.group(1)
            buffer.append(line)
            continue

        if line.strip():
            buffer.append(line)
        elif buffer:
            blocks.append("\n".join(buffer))
            buffer = []

    if buffer:
        blocks.append("\n".join(buffer))
    return blocks


def _block_weight(block: str) -> int:
    """Approximate the number of rich-message blocks in a text block."""
    weight = 0
    in_code = False
    for line in block.split("\n"):
        stripped = line.strip()
        if _FENCE_RE.match(line):
            in_code = not in_code
            weight += 1
            continue
        if in_code or not stripped:
            continue
        if stripped.startswith("|") or _LIST_RE.match(line):
            weight += 1
        elif weight == 0:
            weight = 1
    return max(1, weight)


def _split_long_line(line: str, limit: int) -> list[str]:
    if len(line) <= limit:
        return [line]
    parts: list[str] = []
    current = ""
    for word in line.split(" "):
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = word
            while len(current) > limit:
                parts.append(current[:limit])
                current = current[limit:]
    if current:
        parts.append(current)
    return parts


def _split_code_block(
    block: str, limit: int
) -> list[str]:
    lines = block.split("\n")
    opening = lines[0]
    match = _FENCE_RE.match(opening)
    marker = match.group(1) if match else "```"
    body = lines[1:]
    if body and _fence_closed(body[-1], marker):
        body = body[:-1]

    chunks: list[str] = []
    current: list[str] = []
    overhead = len(opening) + len(marker) + 2

    def flush() -> None:
        nonlocal current
        content = "\n".join(current)
        chunks.append(f"{opening}\n{content}\n{marker}")
        current = []

    for line in body:
        for part in _split_long_line(line, max(1, limit - overhead)):
            candidate = "\n".join(current + [part])
            if current and overhead + len(candidate) > limit:
                flush()
            current.append(part)
    if current:
        flush()
    return chunks or [f"{opening}\n{marker}"]


def _split_table_block(
    block: str, limit: int, max_blocks: int = MAX_RICH_BLOCKS
) -> list[str]:
    lines = block.split("\n")
    non_empty = [line for line in lines if line.strip()]
    if len(non_empty) < 2 or not all(
        line.strip().startswith("|") for line in non_empty
    ):
        return _split_text_block(block, limit, max_blocks)

    header = "\n".join(non_empty[:2])
    rows = non_empty[2:]
    if not rows:
        return [header]
    if len(header) + 2 >= limit:
        return _split_text_block(block, limit, max_blocks)

    chunks: list[str] = []
    current: list[str] = []
    for row in rows:
        row_parts = _split_long_line(row, max(1, limit - len(header) - 1))
        for part in row_parts:
            candidate = "\n".join([header] + current + [part])
            if current and (
                len(candidate) > limit or len(current) + 3 > max_blocks
            ):
                chunks.append("\n".join([header] + current))
                current = [part]
            else:
                current.append(part)
    if current:
        chunks.append("\n".join([header] + current))
    return chunks


def _split_text_block(
    block: str, limit: int, max_blocks: int = MAX_RICH_BLOCKS
) -> list[str]:
    if len(block) <= limit and _block_weight(block) <= max_blocks:
        return [block]

    chunks: list[str] = []
    current: list[str] = []
    current_blocks = 0
    for line in block.split("\n"):
        for part in _split_long_line(line, limit):
            weight = _block_weight(part)
            candidate = "\n".join(current + [part])
            if current and (
                len(candidate) > limit
                or current_blocks + weight > max_blocks
            ):
                chunks.append("\n".join(current))
                current = [part]
                current_blocks = weight
            else:
                current.append(part)
                current_blocks += weight
    if current:
        chunks.append("\n".join(current))
    return chunks


def _split_large_block(
    block: str, limit: int, max_blocks: int = MAX_RICH_BLOCKS
) -> list[str]:
    if block.lstrip().startswith(("```", "~~~")):
        return _split_code_block(block, limit)
    if block.lstrip().startswith("|"):
        return _split_table_block(block, limit, max_blocks)
    return _split_text_block(block, limit, max_blocks)


def split_rich_markdown(
    text: str,
    limit: int = MAX_RICH_CHARS,
    max_blocks: int = MAX_RICH_BLOCKS,
) -> list[str]:
    """Split text into rich-message chunks without cutting code blocks."""
    text = _normalize(text)
    if not text:
        return []
    if len(text) <= limit and _block_weight(text) <= max_blocks:
        return [text]

    blocks = _split_blocks(text)
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    current_blocks = 0

    def flush() -> None:
        nonlocal current, current_len, current_blocks
        if current:
            chunks.append("\n\n".join(current))
            current = []
            current_len = 0
            current_blocks = 0

    for block in blocks:
        weight = _block_weight(block)
        separator = 2 if current else 0
        if current and (
            current_len + separator + len(block) > limit
            or current_blocks + weight > max_blocks
        ):
            flush()
            separator = 0

        if len(block) <= limit and weight <= max_blocks:
            current.append(block)
            current_len += separator + len(block)
            current_blocks += weight
            continue

        flush()
        parts = _split_large_block(block, limit, max_blocks)
        for part in parts[:-1]:
            chunks.append(part)
        current = [parts[-1]]
        current_len = len(parts[-1])
        current_blocks = _block_weight(parts[-1])

    flush()
    return chunks


async def _send_rich(
    bot: Bot,
    *,
    chat_id: int,
    thread_id: Optional[int],
    chunk: str,
    reply_markup: Any = None,
    disable_notification: bool = False,
) -> Any:
    kwargs: dict[str, Any] = {
        "chat_id": chat_id,
        "rich_message": {"markdown": chunk},
    }
    if thread_id is not None:
        kwargs["message_thread_id"] = thread_id
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if disable_notification:
        kwargs["disable_notification"] = True

    for attempt in range(2):
        try:
            return await bot.do_api_request("sendRichMessage", kwargs)
        except RetryAfter as exc:
            if attempt:
                raise
            await asyncio.sleep(exc.retry_after + 1)


async def _send_plain_fallback(
    bot: Bot,
    *,
    chat_id: int,
    thread_id: Optional[int],
    text: str,
    reply_markup: Any = None,
    disable_notification: bool = False,
) -> list[Any]:
    chunks = split_rich_markdown(text, limit=MAX_PLAIN_CHARS)
    results: list[Any] = []
    for index, chunk in enumerate(chunks):
        kwargs: dict[str, Any] = {"chat_id": chat_id}
        if thread_id is not None:
            kwargs["message_thread_id"] = thread_id
        if reply_markup is not None and index == len(chunks) - 1:
            kwargs["reply_markup"] = reply_markup
        if disable_notification:
            kwargs["disable_notification"] = True
        for attempt in range(3):
            try:
                results.append(
                    await bot.send_message(
                        **kwargs,
                        text=render_v2(chunk),
                        parse_mode="MarkdownV2",
                    )
                )
                break
            except RetryAfter as exc:
                if attempt == 2:
                    raise
                await asyncio.sleep(exc.retry_after + 1)
            except BadRequest:
                results.append(
                    await bot.send_message(
                        **kwargs,
                        text=to_plain(chunk),
                    )
                )
                break
    return results


async def send_rich_message(
    bot: Bot,
    *,
    chat_id: int,
    text: str,
    thread_id: Optional[int] = None,
    reply_markup: Any = None,
    disable_notification: bool = False,
) -> list[Any]:
    """Send a rich message, falling back to MarkdownV2 / plain text."""
    text = sanitize_rich_markdown(text)
    chunks = split_rich_markdown(text)
    if not chunks:
        return []

    results: list[Any] = []
    for index, chunk in enumerate(chunks):
        markup = reply_markup if index == len(chunks) - 1 else None
        try:
            results.append(
                await _send_rich(
                    bot,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    chunk=chunk,
                    reply_markup=markup,
                    disable_notification=disable_notification,
                )
            )
        except TelegramError as exc:
            logger.warning(
                "rich_message_failed",
                extra={"error": str(exc), "chunk": index},
            )
            remaining = "\n\n".join(chunks[index:])
            results.extend(
                await _send_plain_fallback(
                    bot,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    text=remaining,
                    reply_markup=reply_markup,
                    disable_notification=disable_notification,
                )
            )
            break
    return results


def result_message_id(result: Any) -> Optional[int]:
    """Extract a Telegram message id from a Bot API dict or PTB object."""
    if isinstance(result, dict):
        value = result.get("message_id")
    else:
        value = getattr(result, "message_id", None)
    return int(value) if isinstance(value, int) else None


def stabilize_partial_markdown(text: str) -> str:
    """Close an open fenced code block before a streaming edit."""
    text = _normalize(text)
    if len(text) > MAX_RICH_CHARS:
        text = text[:MAX_RICH_CHARS]
    fence: Optional[str] = None
    for line in text.split("\n"):
        match = _FENCE_RE.match(line)
        if not match:
            continue
        if fence is None:
            fence = match.group(1)
        elif _fence_closed(line, fence):
            fence = None
    if fence is not None:
        text = f"{text}\n{fence}"
    return text


async def edit_rich_message(
    bot: Bot,
    *,
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: Any = None,
    max_fallback_chars: Optional[int] = None,
) -> Any:
    """Edit an existing message to rich Markdown, with MarkdownV2 fallback."""
    text = sanitize_rich_markdown(stabilize_partial_markdown(text))
    kwargs: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "rich_message": {"markdown": text},
    }
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup

    for attempt in range(2):
        try:
            return await bot.do_api_request("editMessageText", kwargs)
        except RetryAfter as exc:
            if attempt:
                break
            await asyncio.sleep(exc.retry_after + 1)
        except BadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return True
            break
        except TelegramError:
            break

    fallback_text = text
    if max_fallback_chars and len(fallback_text) > max_fallback_chars:
        fallback_text = "…" + fallback_text[-max_fallback_chars:]
    try:
        return await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=render_v2(fallback_text),
            parse_mode="MarkdownV2",
            reply_markup=reply_markup,
        )
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return True
        return await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=to_plain(fallback_text),
            reply_markup=reply_markup,
        )

