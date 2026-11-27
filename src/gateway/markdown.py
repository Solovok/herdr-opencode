"""Render legacy Markdown templates as Telegram MarkdownV2.

The message builders in this project historically use legacy Markdown
(``*bold*``, ``**bold**``, backtick code). MarkdownV2 requires almost every
punctuation character in literal text to be escaped, which is error-prone.
This module escapes the whole string first and then restores the intentional
formatting markers, so dynamic values (session IDs, agent messages, file
contents) are safe by construction.

If Telegram still rejects the result, callers fall back to plain text via
``to_plain``.
"""

from __future__ import annotations

import re

from telegram.helpers import escape_markdown

_CODE_RE = re.compile(r"`([^`]*)`")
_CODE_PLACEHOLDER = "\x00CODE{}\x00"
_BOLD2_RE = re.compile(r"\\\*\\\*(.+?)\\\*\\\*", re.S)
_BOLD_RE = re.compile(r"\\\*(.+?)\\\*", re.S)
_ITALIC_RE = re.compile(r"\\_(.+?)\\_", re.S)
_STRIKE_RE = re.compile(r"\\~(.+?)\\~", re.S)


def _sanitize_code(value: str) -> str:
    # Inside a Telegram code span a backtick would terminate the span. IDs and
    # file contents must not break the message, so replace it instead.
    return value.replace("`", "'").replace("\x00", "")


def render_v2(text: str) -> str:
    """Convert a legacy-Markdown template to a safe MarkdownV2 string."""
    text = str(text)
    code_spans: list[str] = []

    def _extract(match: re.Match[str]) -> str:
        code_spans.append(match.group(1))
        return _CODE_PLACEHOLDER.format(len(code_spans) - 1)

    # Protect code spans before escaping so hyphens/underscores inside IDs do
    # not become backslash-escaped inside the code span.
    protected = _CODE_RE.sub(_extract, text)
    rendered = escape_markdown(protected, version=2)

    # Restore intentional formatting markers. Their content is already escaped
    # by escape_markdown.
    rendered = _BOLD2_RE.sub(r"*\1*", rendered)
    rendered = _BOLD_RE.sub(r"*\1*", rendered)
    rendered = _ITALIC_RE.sub(r"_\1_", rendered)
    rendered = _STRIKE_RE.sub(r"~\1~", rendered)

    def _restore(match: re.Match[str]) -> str:
        index = int(match.group(1))
        value = _sanitize_code(code_spans[index]) if index < len(code_spans) else ""
        return f"`{value}`"

    rendered = re.sub(r"\x00CODE(\d+)\x00", _restore, rendered)
    return rendered


def to_plain(text: str) -> str:
    """Strip Markdown markers and escapes for the plain-text fallback."""
    text = str(text)
    text = re.sub(r"\\([_*\[\]()~`>#+\-=|{}.!\\])", r"\1", text)
    text = text.replace("**", "").replace("*", "").replace("`", "")
    text = text.replace("~", "")
    return text
