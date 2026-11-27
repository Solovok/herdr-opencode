"""System handlers: start, help, status."""

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from ..logging_setup import get_logger
from ..menu import MenuBuilder
from .common import safe_reply_text
from ..bot import get_orchestrator, get_config
from ..client import OrchestratorAPIError
from ..user_errors import format_user_error

logger = get_logger(__name__)

HELP_SHORT = (
    "🤖 *Herdr Control*\n\n"
    "⚡ *Сессии*\n"
    "/sessions — активные сессии\n"
    "/show <id> — карточка сессии\n"
    "/new — новая сессия\n"
    "/import — импорт OpenCode panes\n"
    "/send <id> <текст> — сообщение в сессию\n"
    "/pause|/stop|/complete <id> — управление\n\n"
    "📁 *Проекты*\n"
    "/newproject — новый проект\n"
    "/setfolder <id> <путь> — папка проекта\n\n"
    "💰 *Расходы*\n"
    "/usage [today|week|month] — расходы\n"
    "/budgets — бюджеты\n"
    "/newbudget — новый бюджет\n\n"
    "🖥 *Система*\n"
    "/status — статус системы\n"
    "/machines — машины\n"
    "/id — Telegram IDs\n\n"
    "📚 *Проекты и история* — кнопки в /start.\n"
    "🗄 *Архив сессии* — в теме: /archive или «В архив».\n\n"
    "/help full — подробно по каждой команде."
)

HELP_FULL = (
    "📖 *Подробная справка*\n\n"
    "🖥 *Система*\n"
    "/start — главное меню: проекты, история, расходы, бюджеты, настройки.\n"
    "/status — машины онлайн, активные сессии и ожидания.\n"
    "/machines — машины, доступность runtime и Herdr helper.\n"
    "/id — ID пользователя, чата и темы; нужно для настройки доступа.\n\n"
    "⚡ *Сессии*\n"
    "/sessions — активные сессии (до 10 кнопок).\n"
    "/show <session_id> — карточка, последние сообщения, разрешения и вопросы.\n"
    "/new — мастер новой сессии: проект → машина → модель → папка.\n"
    "/import — импорт существующих OpenCode panes и создание тем.\n"
    "/send <session_id> <текст> — отправить сообщение в сессию.\n"
    "/pause <session_id> — приостановить.\n"
    "/stop <session_id> — остановить.\n"
    "/complete <session_id> — завершить задачу; сессия и тема остаются.\n\n"
    "📁 *Проекты*\n"
    "/newproject — создать проект: ID, имя, репозиторий, рабочая папка.\n"
    "/setfolder <project_id> <абсолютный путь> — изменить рабочую папку.\n\n"
    "💰 *Расходы и бюджеты*\n"
    "/usage [today|week|month] — расходы за период (по умолчанию неделя).\n"
    "/budgets — список бюджетов.\n"
    "/newbudget — создать бюджет: global, project, session, account, provider, model.\n\n"
    "🔐 *Разрешения и формы*\n"
    "/approve <permission_id> [always] — разрешить действие.\n"
    "/deny <permission_id> [always] — отклонить.\n"
    "/answer <session_id> <form_id> <текст|JSON> — ответить на вопрос агента.\n\n"
    "🗂 *Архив*\n"
    "В теме сессии: /archive или кнопка «🗄 В архив».\n"
    "Из General: /sessions → сессия → «🗄 В архив».\n"
    "Сессия убирается из активных, pane закрывается, тема удаляется.\n"
    "Сообщения и история сохраняются; восстановление — «История» в /start.\n"
    "«✅ Завершить» только завершает задачу и оставляет тему.\n\n"
    "⌨️ *Прочее*\n"
    "/help — кратко.\n"
    "/help full — эта справка.\n"
    "/cancel — отменить текущий диалог или ввод.\n"
    "/exit — выйти из режима чата."
)


def _chunks(text: str, limit: int = 3800) -> list[str]:
    """Split a help message into Telegram-safe chunks."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = block
    if current:
        parts.append(current)
    return parts



async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command — show main menu.

    Args:
        update: Telegram update
        context: Bot context
    """
    user_id = update.effective_user.id
    logger.info("start_command", user_id=user_id)

    from .common import authorized, rate_limited

    if not authorized(update):
        logger.warning("unauthorized_access", user_id=user_id)
        await safe_reply_text(update.message, 
            "❌ У вас нет доступа к этому боту.\n"
            "Обратитесь к администратору."
        )
        return
    if rate_limited(update):
        await safe_reply_text(update.message, "⏳ Слишком много запросов. Подождите минуту.")
        return

    # Show main menu from the single source of truth.
    reply_markup = MenuBuilder.create_main_menu()

    text = (
        "🤖 *Herdr Control*\n\n"
        "Удалённое управление AI coding сессиями\n\n"
        "Выберите раздел:"
    )

    await safe_reply_text(update.message, 
        text,
        reply_markup=reply_markup,
        parse_mode="Markdown",
    )


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Diagnostic IDs for setting up the forum group."""
    from .common import authorized

    if not authorized(update):
        return
    chat = update.effective_chat
    message = update.effective_message
    lines = [
        "🆔 *Идентификаторы Telegram*",
        f"Пользователь: `{update.effective_user.id}`",
        f"Чат: `{chat.id}`",
        f"Тип чата: `{chat.type}`",
        f"Форум: `{getattr(chat, 'is_forum', False)}`",
        f"Тема сообщения: `{getattr(message, 'message_thread_id', None)}`",
        f"Сообщение в теме: `{getattr(message, 'is_topic_message', False)}`",
    ]
    await safe_reply_text(update.effective_message, "\n".join(lines))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help command.

    Args:
        update: Telegram update
        context: Bot context
    """
    user_id = update.effective_user.id
    logger.info("help_command", user_id=user_id)

    from .common import authorized, rate_limited

    if not authorized(update):
        await safe_reply_text(update.message, "❌ У вас нет доступа к этому боту.")
        return
    if rate_limited(update):
        await safe_reply_text(update.message, "⏳ Слишком много запросов. Подождите минуту.")
        return

    text = HELP_SHORT
    if context.args and context.args[0].lower() in ("full", "подробно", "полная"):
        text = HELP_FULL
    for chunk in _chunks(text):
        await safe_reply_text(update.message, chunk, parse_mode="Markdown")


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /status command — quick system status.

    Args:
        update: Telegram update
        context: Bot context
    """
    user_id = update.effective_user.id
    logger.info("status_command", user_id=user_id)

    from .common import authorized, rate_limited

    if not authorized(update):
        await safe_reply_text(update.message, "❌ У вас нет доступа к этому боту.")
        return
    if rate_limited(update):
        await safe_reply_text(update.message, "⏳ Слишком много запросов. Подождите минуту.")
        return

    orchestrator = get_orchestrator()

    try:
        # Get machines
        machines = await orchestrator.list_machines()
        machines_online = sum(1 for m in machines if m.online_status)

        # Get sessions
        sessions = await orchestrator.list_sessions()
        active_sessions = sum(
            1 for s in sessions
            if s.status in ["running", "waiting_user", "waiting_permission"]
        )
        waiting_sessions = sum(
            1 for s in sessions
            if s.status in ["waiting_user", "waiting_permission"]
        )

        # Format status
        text = (
            "📊 *Статус системы*\n\n"
            f"🖥 Машины: {machines_online}/{len(machines)} онлайн\n"
            f"⚡ Активных сессий: {active_sessions}\n"
            f"⏸ Ожидают действия: {waiting_sessions}\n"
        )

        # Show current session if any
        running = [s for s in sessions if s.status == "running"]
        if running:
            session = running[0]
            machine = next((m for m in machines if m.id == session.owner_machine_id), None)
            machine_name = machine.name if machine else session.owner_machine_id

            text += (
                f"\n*Текущая сессия ({machine_name}):*\n"
                f"• Проект: {session.project_id}\n"
                f"• Модель: {session.model_id or 'не указана'}\n"
                f"• Статус: {session.status}\n"
            )

        keyboard = [[InlineKeyboardButton("🏠 Главное меню", callback_data="menu:main")]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await safe_reply_text(update.message, 
            text,
            reply_markup=reply_markup,
            parse_mode="Markdown",
        )

    except OrchestratorAPIError as e:
        logger.error("status_command_error", error=str(e), status_code=e.status_code)
        await safe_reply_text(update.message, f"❌ {format_user_error(e)}")
    except Exception as e:
        logger.error("status_command_unexpected_error", error=str(e), exc_info=True)
        await safe_reply_text(update.message, f"❌ {format_user_error(e)}")
