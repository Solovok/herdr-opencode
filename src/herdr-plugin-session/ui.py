"""Small curses UI used by the Herdr session popup."""

from __future__ import annotations

import curses
import textwrap
from typing import Any, Optional


class UI:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.height, self.width = stdscr.getmaxyx()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)
        self.color = curses.has_colors()
        if self.color:
            curses.start_color()
            try:
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_YELLOW, -1)
                curses.init_pair(3, curses.COLOR_RED, -1)
            except curses.error:
                self.color = False

    # ---------------------------------------------------------------- drawing
    def _resize(self) -> None:
        self.height, self.width = self.stdscr.getmaxyx()

    def _add(self, y: int, x: int, text: str, attr: int = 0) -> None:
        if y < 0 or y >= self.height or x < 0 or x >= self.width:
            return
        limit = max(0, self.width - x - 1)
        if limit == 0:
            return
        try:
            self.stdscr.addstr(y, x, text[:limit], attr)
        except curses.error:
            pass

    def _frame(self, title: str) -> None:
        self.stdscr.erase()
        self._resize()
        try:
            self.stdscr.box()
        except curses.error:
            pass
        accent = curses.color_pair(1) | curses.A_BOLD if self.color else curses.A_BOLD
        self._add(0, 2, f" {title} ", accent)
        self.stdscr.refresh()

    def _footer(self, text: str) -> None:
        attr = curses.A_DIM
        self._add(self.height - 2, 2, text, attr)

    def _wrap(self, text: str, width: Optional[int] = None) -> list[str]:
        width = width or max(20, self.width - 6)
        lines: list[str] = []
        for paragraph in str(text).splitlines() or [""]:
            if not paragraph:
                lines.append("")
                continue
            lines.extend(textwrap.wrap(paragraph, width=width) or [""])
        return lines

    @staticmethod
    def _is_enter(key) -> bool:
        return key in (curses.KEY_ENTER, 10, 13, "\n", "\r")

    @staticmethod
    def _is_escape(key) -> bool:
        return key in (27, "\x1b")

    @staticmethod
    def _is_backspace(key) -> bool:
        return key in (curses.KEY_BACKSPACE, 8, 127, "\b", "\x7f")

    # ---------------------------------------------------------------- dialogs
    def select(
        self,
        title: str,
        options: list[dict[str, Any]],
        hint: str = "",
    ) -> Optional[Any]:
        query = ""
        index = 0
        offset = 0

        while True:
            self._frame(title)
            self._resize()
            filtered = [
                option
                for option in options
                if query.lower()
                in (
                    f"{option.get('title', '')} {option.get('description', '')}"
                ).lower()
            ]
            if not filtered:
                index = 0
                offset = 0
            else:
                index = min(index, len(filtered) - 1)

            row = 2
            if hint:
                self._add(row, 2, hint, curses.A_DIM)
                row += 1
            self._add(row, 2, f"Поиск: {query}")
            row += 2

            visible = max(1, self.height - row - 2)
            if index < offset:
                offset = index
            if index >= offset + visible:
                offset = index - visible + 1

            for position, option in enumerate(filtered[offset : offset + visible]):
                selected = offset + position == index
                text = option.get("title", "")
                description = option.get("description")
                if description:
                    text = f"{text}  ·  {description}"
                attr = curses.A_REVERSE if selected else 0
                self._add(row + position, 2, text, attr)

            if not filtered:
                self._add(row, 2, "Ничего не найдено", curses.A_DIM)

            self._footer(
                "↑/↓ выбор · Enter выбрать · Esc отмена · печатайте для поиска"
            )
            self.stdscr.refresh()

            key = self.stdscr.get_wch()
            if key == curses.KEY_UP or key == "k":
                index = max(0, index - 1)
            elif key == curses.KEY_DOWN or key == "j":
                index = min(max(0, len(filtered) - 1), index + 1)
            elif self._is_enter(key):
                if filtered:
                    return filtered[index].get("value")
                return None
            elif self._is_escape(key) or key == "q":
                return None
            elif self._is_backspace(key):
                query = query[:-1]
                index = 0
                offset = 0
            elif isinstance(key, str) and len(key) == 1 and key.isprintable():
                query += key
                index = 0
                offset = 0

    def alert(self, title: str, message: str) -> None:
        lines = self._wrap(message)
        offset = 0
        while True:
            self._frame(title)
            self._resize()
            visible = max(1, self.height - 5)
            if offset > max(0, len(lines) - visible):
                offset = max(0, len(lines) - visible)
            for position, line in enumerate(lines[offset : offset + visible]):
                self._add(2 + position, 2, line)
            self._footer("↑/↓ прокрутка · Enter/Esc закрыть")
            self.stdscr.refresh()

            key = self.stdscr.get_wch()
            if self._is_enter(key) or self._is_escape(key) or key == "q":
                return
            if key == curses.KEY_UP:
                offset = max(0, offset - 1)
            elif key == curses.KEY_DOWN:
                offset = min(max(0, len(lines) - visible), offset + 1)

    def confirm(
        self,
        title: str,
        message: str,
        confirm_label: str = "Да",
        cancel_label: str = "Нет",
    ) -> bool:
        lines = self._wrap(message)
        while True:
            self._frame(title)
            self._resize()
            for position, line in enumerate(lines[: max(1, self.height - 6)]):
                self._add(2 + position, 2, line)
            self._footer(
                f"Enter — {confirm_label} · Esc — {cancel_label}"
            )
            self.stdscr.refresh()

            key = self.stdscr.get_wch()
            if self._is_enter(key):
                return True
            if self._is_escape(key) or key in ("q", "n", "н"):
                return False
