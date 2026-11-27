"""Menu builder for InlineKeyboard navigation."""

from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup


@dataclass
class MenuItem:
    """Menu item definition."""

    label: str
    callback_data: str
    icon: Optional[str] = None

    def to_button(self) -> InlineKeyboardButton:
        """Convert to InlineKeyboardButton.

        Returns:
            Button
        """
        text = f"{self.icon} {self.label}" if self.icon else self.label
        return InlineKeyboardButton(text, callback_data=self.callback_data)


@dataclass
class MenuRow:
    """Menu row (one or more buttons)."""

    items: list[MenuItem | InlineKeyboardButton]

    def to_buttons(self) -> list[InlineKeyboardButton]:
        """Convert to buttons.

        Returns:
            List of buttons
        """
        return [
            item.to_button() if isinstance(item, MenuItem) else item
            for item in self.items
        ]


class MenuBuilder:
    """Builder for InlineKeyboard menus."""

    def __init__(self):
        """Initialize builder."""
        self.rows: list[MenuRow] = []

    def add_row(self, *items: MenuItem) -> "MenuBuilder":
        """Add row of buttons.

        Args:
            *items: Menu items (1-3 per row recommended)

        Returns:
            Self for chaining
        """
        self.rows.append(MenuRow(list(items)))
        return self

    def add_button(self, label: str, callback_data: str, icon: Optional[str] = None) -> "MenuBuilder":
        """Add single button on new row.

        Args:
            label: Button label
            callback_data: Callback data
            icon: Optional emoji icon

        Returns:
            Self for chaining
        """
        item = MenuItem(label=label, callback_data=callback_data, icon=icon)
        self.rows.append(MenuRow([item]))
        return self

    def add_navigation(
        self,
        back: Optional[str] = None,
        home: Optional[str] = None,
    ) -> "MenuBuilder":
        """Add navigation row (back/home buttons).

        Args:
            back: Back callback data (adds "🔙 Назад" button)
            home: Home callback data (adds "🏠 Главное меню" button)

        Returns:
            Self for chaining
        """
        items = []

        if back:
            items.append(MenuItem(label="Назад", callback_data=back, icon="🔙"))

        if home:
            items.append(MenuItem(label="Главное меню", callback_data=home, icon="🏠"))

        if items:
            self.rows.append(MenuRow(items))

        return self

    def add_pagination(
        self,
        prev_callback: Optional[str] = None,
        next_callback: Optional[str] = None,
        page_info: Optional[str] = None,
    ) -> "MenuBuilder":
        """Add pagination row.

        Args:
            prev_callback: Previous page callback
            next_callback: Next page callback
            page_info: Page info text (e.g. "1/5")

        Returns:
            Self for chaining
        """
        items = []

        if prev_callback:
            items.append(MenuItem(label="◀️", callback_data=prev_callback))

        if page_info:
            # Non-clickable page info (use noop callback)
            items.append(MenuItem(label=page_info, callback_data="noop"))

        if next_callback:
            items.append(MenuItem(label="▶️", callback_data=next_callback))

        if items:
            self.rows.append(MenuRow(items))

        return self

    def build(self) -> InlineKeyboardMarkup:
        """Build InlineKeyboardMarkup.

        Returns:
            Keyboard markup
        """
        keyboard = [row.to_buttons() for row in self.rows]
        return InlineKeyboardMarkup(keyboard)

    @classmethod
    def create_main_menu(cls) -> InlineKeyboardMarkup:
        """Create main menu.

        Returns:
            Main menu keyboard
        """
        return (
            cls()
            .add_button("Статус системы", "menu:system_status", "📊")
            .add_button("Машины", "menu:machines", "🖥")
            .add_button("Проекты", "project:list", "📁")
            .add_button("История", "menu:history", "📚")
            .add_row(
                MenuItem("Новая сессия", "new:start", "➕"),
                MenuItem("Новый проект", "new:project_new", "📁"),
            )
            .add_button("Расходы", "menu:usage", "💰")
            .add_button("Бюджеты", "menu:budgets", "🎯")
            .add_button("Настройки", "menu:settings", "⚙️")
            .build()
        )


class CallbackData:
    """Callback data builder and parser."""

    SEPARATOR = ":"
    MAX_LENGTH = 64  # Telegram limit

    @classmethod
    def encode(cls, action: str, *args: str) -> str:
        """Encode callback data.

        Args:
            action: Action name
            *args: Additional parameters

        Returns:
            Encoded callback data

        Raises:
            ValueError: If encoded data exceeds 64 bytes
        """
        parts = [action] + list(args)
        data = cls.SEPARATOR.join(parts)

        if len(data.encode()) > cls.MAX_LENGTH:
            raise ValueError(f"Callback data too long: {len(data.encode())} bytes (max {cls.MAX_LENGTH})")

        return data

    @classmethod
    def decode(cls, data: str) -> tuple[str, list[str]]:
        """Decode callback data.

        Args:
            data: Callback data

        Returns:
            Tuple of (action, args)
        """
        parts = data.split(cls.SEPARATOR)
        return parts[0], parts[1:]

    @classmethod
    def create_short_id(cls, full_id: str) -> str:
        """Create short ID for long identifiers.

        Args:
            full_id: Full identifier (e.g. "session:sess_abc123")

        Returns:
            Short ID (e.g. "s:abc")
        """
        # Simple truncation for now
        # TODO: store mapping in state if needed
        prefix, *rest = full_id.split("_")
        short = prefix[0]
        if rest:
            short += ":" + rest[0][:8]
        return short
