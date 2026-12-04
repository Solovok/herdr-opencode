"""Telegram bot initialization and main application."""

import asyncio
import hashlib
import hmac
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from telegram import Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

from .config import Config, load_config
from .logging_setup import setup_logging, get_logger
from .db import Database, db as db_instance
from .client import OrchestratorClient
from .notifications import EventPoller
from .topics.service import ForumTopicService
from .topics.store import TopicStore
from .streaming import StreamManager
from .webhook import WebhookProcessor
from .watchdog import PendingUpdatesWatchdog, TelegramWatchdog
from .voice_ingress import VoiceIngressError, VoiceIngressService, parse_wav

logger = get_logger(__name__)

# Bot API connection pools. Long polling gets its own small pool so a stalled
# getUpdates call cannot occupy the connections needed to send messages.
API_POOL_SIZE = 32
UPDATES_POOL_SIZE = 2
CONNECT_TIMEOUT = 10.0
API_READ_TIMEOUT = 20.0
WRITE_TIMEOUT = 20.0
POOL_TIMEOUT = 10.0
UPDATES_READ_TIMEOUT = 40.0

# Three failed probes in a row mean the pool is wedged; systemd restarts us.
WATCHDOG_INTERVAL = 30.0
WATCHDOG_TIMEOUT = 15.0
WATCHDOG_MAX_FAILURES = 3

# Startup waits for Telegram/proxy to answer instead of exiting into a
# systemd restart loop while the proxy is still reconnecting after a reboot.
INITIALIZE_RETRY_MIN_DELAY = 2.0
INITIALIZE_RETRY_MAX_DELAY = 60.0


# Global instances
app_config: Config | None = None
bot_app: Application | None = None
orchestrator_client: OrchestratorClient | None = None
db_instance_ref: Database | None = None
event_poller: EventPoller | None = None
topic_store: TopicStore | None = None
forum_service: ForumTopicService | None = None
stream_manager: StreamManager | None = None
webhook_processor: WebhookProcessor | None = None
telegram_watchdog: TelegramWatchdog | None = None
pending_updates_watchdog: PendingUpdatesWatchdog | None = None
voice_service: VoiceIngressService | None = None


async def initialize_bot_with_retry(
    application: Application,
    *,
    config: Config | None = None,
    initial_delay: float = INITIALIZE_RETRY_MIN_DELAY,
    max_delay: float = INITIALIZE_RETRY_MAX_DELAY,
) -> None:
    """Initialize the bot, waiting for the Bot API instead of exiting.

    After a reboot the proxy can be unavailable for a while.  Exiting on the
    first ``TimedOut`` turns that into a systemd restart loop; waiting keeps
    the process alive and lets it recover as soon as the proxy answers.
    """
    delay = initial_delay
    attempt = 0
    while True:
        try:
            await application.initialize()
            return
        except (NetworkError, TimedOut) as exc:
            attempt += 1
            logger.warning(
                "telegram_initialize_retry",
                attempt=attempt,
                delay=delay,
                error=str(exc),
            )
            # A failed proxy connection can leave every HTTPX pool slot
            # occupied.  The bot object keeps the same request pools across
            # retries, so without replacing them the process can retry forever
            # with "Pool timeout" even after Telegram is reachable again.
            await swap_telegram_requests(application, config)
            await asyncio.sleep(delay)
            delay = min(delay * 2, max_delay)


class UpdateActivity:
    """Track whether a Telegram update handler is currently running.

    Killing the process while a handler is in flight silently drops the action
    the user just requested, so the polling watchdog uses this to hold off.
    """

    def __init__(self) -> None:
        self.in_flight = 0

    def busy(self) -> bool:
        return self.in_flight > 0


def track_update_activity(
    application: Application, activity: UpdateActivity
) -> None:
    """Count running update handlers around ``Application.process_update``."""
    original = application.process_update

    async def process_update(update: object) -> None:
        activity.in_flight += 1
        try:
            await original(update)
        finally:
            activity.in_flight -= 1

    application.process_update = process_update


async def swap_telegram_requests(
    application: Application, config: Config | None = None
) -> None:
    """Replace the bot request objects with freshly built connection pools.

    Closing the old clients is not enough: a wedged client can hold sockets
    that never return to its pool.  Only a brand-new client restores the
    ability to talk to Telegram, so the old ones are abandoned and their idle
    connections closed on a best-effort basis.
    """
    bot = getattr(application, "bot", None)
    old = tuple(getattr(bot, "_request", ()) or ())
    resolved = config or app_config
    swapped = bot is not None and resolved is not None

    if swapped:
        api_request, updates_request = build_telegram_requests(resolved)
        # Bot keeps (getUpdates request, API request) in this order.
        bot._request = (updates_request, api_request)

    for request in old:
        if request is None:
            continue
        try:
            await asyncio.wait_for(request.shutdown(), timeout=5)
        except Exception as exc:  # noqa: BLE001 - best effort recovery
            logger.debug("telegram_request_shutdown_failed", error=str(exc))
    logger.info("telegram_request_pools_reset", swapped=swapped)


def build_telegram_requests(config: Config) -> tuple[HTTPXRequest, HTTPXRequest]:
    """Build separate connection pools for Bot API calls and long polling."""
    proxy = config.telegram.proxy
    api_request = HTTPXRequest(
        connection_pool_size=API_POOL_SIZE,
        connect_timeout=CONNECT_TIMEOUT,
        read_timeout=API_READ_TIMEOUT,
        write_timeout=WRITE_TIMEOUT,
        pool_timeout=POOL_TIMEOUT,
        proxy=proxy,
    )
    updates_request = HTTPXRequest(
        connection_pool_size=UPDATES_POOL_SIZE,
        connect_timeout=CONNECT_TIMEOUT,
        read_timeout=UPDATES_READ_TIMEOUT,
        write_timeout=WRITE_TIMEOUT,
        pool_timeout=POOL_TIMEOUT,
        proxy=proxy,
    )
    return api_request, updates_request


async def post_voice_transcript(session_id: str, text: str) -> None:
    """Show the watch transcript in the session topic as a normal message."""
    forum = forum_service
    if forum is None:
        return
    remaining = (text or "").strip()
    if not remaining:
        return

    prefix = "🎤 Голосовое сообщение (расшифровка):"
    chunks: list[str] = []
    while len(remaining) > 3900:
        cut = remaining.rfind(" ", 0, 3900)
        if cut < 2000:
            cut = 3900
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)

    total = len(chunks)
    for index, chunk in enumerate(chunks, start=1):
        label = prefix if total == 1 else f"{prefix} ({index}/{total})"
        await forum.send(session_id, f"{label}\n{chunk}")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """FastAPI lifespan context manager."""
    global app_config, bot_app, orchestrator_client, db_instance_ref, event_poller, topic_store, forum_service, stream_manager, webhook_processor, telegram_watchdog, pending_updates_watchdog, voice_service

    telegram_watchdog = None
    pending_updates_watchdog = None

    # Load config
    app_config = load_config()

    from .preferences import set_timezone

    set_timezone(app_config.ui.timezone)

    # Setup logging
    setup_logging(
        level=app_config.logging.level,
        log_format=app_config.logging.format,
        log_file=app_config.logging.file,
        redact=app_config.logging.redact_secrets,
    )

    logger.info("gateway_starting", version="0.1.0")

    # Initialize database
    db_instance_ref = Database(app_config.state.db_path)
    await db_instance_ref.create_tables()
    logger.info("database_initialized", db_path=app_config.state.db_path)

    # Ensure whitelisted chats receive notifications by default. Existing
    # explicit choices are preserved because subscribe() uses INSERT OR IGNORE.
    from .notifications.subscriptions import SubscriptionManager

    subscription_manager = SubscriptionManager(db_instance_ref)
    default_chats = (
        app_config.telegram.whitelist_chat_ids
        or app_config.telegram.whitelist_user_ids
    )
    for chat_id in default_chats:
        await subscription_manager.subscribe_all(chat_id)
    logger.info("default_subscriptions_initialized", chats=default_chats)

    # Initialize Orchestrator client
    orchestrator_client = OrchestratorClient(
        api_url=app_config.orchestrator.api_url,
        timeout=app_config.orchestrator.timeout,
        max_attempts=app_config.orchestrator.retry.max_attempts,
        backoff_factor=app_config.orchestrator.retry.backoff_factor,
    )

    # Check Orchestrator health
    try:
        health = await orchestrator_client.health_check()
        logger.info("orchestrator_connected", health=health)
    except Exception as e:
        logger.error("orchestrator_connection_failed", error=str(e))
        # Continue anyway — может быть временная проблема

    # Watch voice ingress: durable inbox + background transcription into one
    # session.  Only enabled when a token and a target session are configured.
    voice_service = None
    if app_config.voice_ingress.enabled:
        voice_service = VoiceIngressService(
            db_instance_ref,
            app_config,
            orchestrator_client,
            on_transcript=post_voice_transcript,
        )
        await voice_service.resume()
        logger.info(
            "voice_ingress_enabled",
            session_id=app_config.voice_ingress.session_id,
            store_dir=str(voice_service.store_dir),
        )

    # Initialize Telegram bot.  The two pools are deliberately separate: the
    # long-poll connection must not compete with message delivery, and neither
    # pool may grow beyond what the Bot API actually needs.
    api_request, updates_request = build_telegram_requests(app_config)
    logger.info(
        "telegram_requests_configured",
        api_pool_size=API_POOL_SIZE,
        updates_pool_size=UPDATES_POOL_SIZE,
        pool_timeout=POOL_TIMEOUT,
        proxy_enabled=bool(app_config.telegram.proxy),
    )

    bot_app = (
        Application.builder()
        .token(app_config.telegram.bot_token)
        .request(api_request)
        # getUpdates uses a separate request object; without this it bypasses
        # the proxy and times out on networks where Telegram is blocked.
        .get_updates_request(updates_request)
        .build()
    )

    # Know when a handler is running: the polling watchdog must not kill the
    # process in the middle of a user action.
    update_activity = UpdateActivity()
    track_update_activity(bot_app, update_activity)

    # Register handlers
    await register_handlers(bot_app)

    # Initialize bot (waits through a proxy outage after a reboot)
    await initialize_bot_with_retry(bot_app, config=app_config)

    # Forum-topic transport (optional until the group is configured).
    if app_config.telegram.forum.enabled:
        if not app_config.telegram.forum.chat_id:
            raise RuntimeError("telegram.forum.enabled requires telegram.forum.chat_id")
        topic_store = TopicStore(db_instance_ref)
        forum_service = ForumTopicService(
            bot_app.bot,
            topic_store,
            chat_id=app_config.telegram.forum.chat_id,
            pin_panel=app_config.telegram.forum.pin_panel,
        )
        logger.info(
            "forum_transport_enabled",
            chat_id=app_config.telegram.forum.chat_id,
            general_thread_id=app_config.telegram.forum.general_thread_id,
        )

    stream_manager = None
    if app_config.streaming.enabled and topic_store and forum_service:
        stream_manager = StreamManager(
            orchestrator_client,
            bot_app.bot,
            topic_store,
            app_config.streaming,
            db_instance_ref,
        )
        await stream_manager.start()

    if app_config.telegram.webhook.enabled:
        webhook_config = app_config.telegram.webhook
        if not webhook_config.url:
            raise RuntimeError("telegram.webhook.enabled requires telegram.webhook.url")

        await bot_app.start()
        webhook_processor = WebhookProcessor(bot_app, db_instance_ref)
        await webhook_processor.start()

        await bot_app.bot.set_webhook(
            url=webhook_config.url,
            secret_token=webhook_config.secret_token or None,
            max_connections=webhook_config.max_connections,
            allowed_updates=webhook_config.allowed_updates or None,
            drop_pending_updates=webhook_config.drop_pending_updates,
        )
        logger.info(
            "webhook_set",
            url=webhook_config.url,
            secret_token=bool(webhook_config.secret_token),
            max_connections=webhook_config.max_connections,
        )
    else:
        # Start polling
        await bot_app.start()
        await bot_app.updater.start_polling(drop_pending_updates=False)
        logger.info("polling_started")

    # Recover from a wedged connection pool without manual intervention.
    # A soft reset swaps the HTTP clients in place; only a client that stays
    # wedged after that costs a process restart.
    telegram_watchdog = TelegramWatchdog(
        bot_app.bot.get_me,
        interval=WATCHDOG_INTERVAL,
        timeout=WATCHDOG_TIMEOUT,
        max_failures=WATCHDOG_MAX_FAILURES,
        soft_reset=lambda: swap_telegram_requests(bot_app, app_config),
    )
    await telegram_watchdog.start()

    # getMe can recover while the separate getUpdates long poll stays stuck.
    pending_updates_watchdog = PendingUpdatesWatchdog(
        bot_app.bot.get_webhook_info,
        interval=WATCHDOG_INTERVAL,
        timeout=WATCHDOG_TIMEOUT,
        max_failures=WATCHDOG_MAX_FAILURES,
        soft_reset=lambda: swap_telegram_requests(bot_app, app_config),
        is_busy=update_activity.busy,
    )
    await pending_updates_watchdog.start()

    # Start event poller (if enabled)
    event_poller = None
    if app_config.event_polling.enabled:
        event_poller = EventPoller(
            orchestrator=orchestrator_client,
            bot_app=bot_app,
            db=db_instance_ref,
            config=app_config,
            forum_service=forum_service,
            topic_store=topic_store,
            stream_manager=stream_manager,
            voice_service=voice_service,
        )
        await event_poller.start()
        logger.info("event_poller_started")

    logger.info("gateway_ready")

    yield

    # Shutdown
    logger.info("gateway_shutting_down")

    if pending_updates_watchdog:
        await pending_updates_watchdog.stop()

    if telegram_watchdog:
        await telegram_watchdog.stop()

    if stream_manager:
        await stream_manager.stop()

    if event_poller:
        await event_poller.stop()

    if voice_service:
        await voice_service.close()

    if webhook_processor:
        await webhook_processor.stop()

    if bot_app:
        if app_config.telegram.webhook.enabled:
            await bot_app.bot.delete_webhook()
        else:
            # For polling, the Updater owns a background task; stop it before
            # stopping the Application, otherwise shutdown raises
            # "This Updater is still running!".
            if bot_app.updater and bot_app.updater.running:
                await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()

    if orchestrator_client:
        await orchestrator_client.close()

    if db_instance_ref:
        await db_instance_ref.close()

    logger.info("gateway_stopped")


# FastAPI app
app = FastAPI(
    title="Herdr Telegram Gateway",
    version="0.1.0",
    lifespan=lifespan,
)


@app.post("/telegram-webhook")
async def telegram_webhook(request: Request) -> Response:
    """Handle Telegram webhook: validate secret, deduplicate, enqueue."""
    if not app_config or not app_config.telegram.webhook.enabled:
        return Response(status_code=404)
    if not bot_app or not webhook_processor:
        return Response(status_code=503)

    expected_secret = app_config.telegram.webhook.secret_token
    if expected_secret:
        received_secret = request.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )
        if not hmac.compare_digest(received_secret, expected_secret):
            logger.warning("webhook_secret_rejected")
            return Response(status_code=403)

    try:
        data = await request.json()
        update = Update.de_json(data, bot_app.bot)
    except Exception as exc:  # noqa: BLE001
        logger.warning("webhook_invalid_payload", error=str(exc))
        return Response(status_code=400)

    if update is None or update.update_id is None:
        logger.warning("webhook_missing_update_id")
        return Response(status_code=400)

    try:
        await webhook_processor.enqueue(update)
    except asyncio.QueueFull:
        logger.warning("webhook_queue_full", update_id=update.update_id)
        return Response(status_code=503)
    except Exception as exc:  # noqa: BLE001
        logger.error("webhook_enqueue_failed", error=str(exc), exc_info=True)
        return Response(status_code=500)

    return Response(status_code=200)


def _voice_authorized(request: Request) -> bool:
    cfg = app_config
    if not cfg or not cfg.voice_ingress.enabled:
        return False
    token = cfg.voice_ingress.token or ""
    header = request.headers.get("authorization", "")
    return (
        bool(token)
        and header.startswith("Bearer ")
        and hmac.compare_digest(header[7:], token)
    )


@app.post("/audio")
async def voice_audio(request: Request) -> Response:
    """Accept a watch voice message: raw WAV, bearer token, Idempotency-Key.

    Returns 200 as soon as the message is stored durably; transcription and
    delivery to the session happen in the background.
    """
    cfg = app_config
    if not cfg or not cfg.voice_ingress.enabled or voice_service is None:
        return JSONResponse({"ok": False, "error": "disabled"}, status_code=404)
    if not _voice_authorized(request):
        logger.warning("voice_ingress_unauthorized")
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

    key = (request.headers.get("idempotency-key") or "").strip()
    try:
        uuid.UUID(key)
    except (ValueError, AttributeError):
        return JSONResponse(
            {"ok": False, "error": "invalid idempotency key"}, status_code=400
        )

    data = await request.body()
    if not data:
        return JSONResponse({"ok": False, "error": "empty body"}, status_code=400)
    if len(data) > cfg.voice_ingress.max_bytes:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)

    try:
        duration = parse_wav(
            data,
            min_seconds=cfg.voice_ingress.min_seconds,
            max_seconds=cfg.voice_ingress.max_seconds,
        )
    except VoiceIngressError as exc:
        logger.warning(
            "voice_ingress_invalid", voice_id=key, error=str(exc)
        )
        return JSONResponse(
            {"ok": False, "error": str(exc)}, status_code=exc.status
        )

    sha256 = hashlib.sha256(data).hexdigest()
    target = request.query_params.get("target") or request.headers.get(
        "x-voice-target"
    )
    try:
        session_id = voice_service.resolve_target(target)
    except VoiceIngressError as exc:
        return JSONResponse(
            {"ok": False, "error": str(exc)}, status_code=exc.status
        )

    try:
        result = await voice_service.accept(
            key, data, sha256, duration, session_id=session_id
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "voice_ingress_store_failed", voice_id=key, error=str(exc)
        )
        return JSONResponse(
            {"ok": False, "error": "store failed"}, status_code=503
        )

    if result == "conflict":
        return JSONResponse(
            {"ok": False, "error": "idempotency key reused with other audio"},
            status_code=409,
        )
    return JSONResponse(
        {"ok": True, "duplicate": result == "duplicate"}, status_code=200
    )


@app.get("/audio/targets")
async def voice_targets(request: Request) -> Response:
    """Selectable destinations for the watch (labels only)."""
    if not _voice_authorized(request):
        return JSONResponse({"ok": False}, status_code=401)
    if voice_service is None:
        return JSONResponse({"ok": False}, status_code=503)
    return JSONResponse({"ok": True, **voice_service.targets_payload()})


@app.get("/audio/{voice_id}")
async def voice_audio_status(voice_id: str, request: Request) -> Response:
    """Status/transcript of an accepted voice message (reply path foundation)."""
    if not _voice_authorized(request):
        return JSONResponse({"ok": False}, status_code=401)
    if voice_service is None:
        return JSONResponse({"ok": False}, status_code=404)
    row = await voice_service.get(voice_id)
    if row is None:
        return JSONResponse(
            {"ok": False, "error": "not found"}, status_code=404
        )
    return JSONResponse(
        {
            "ok": True,
            "id": row.id,
            "status": row.status,
            "duration": row.duration,
            "transcript": row.transcript,
            "reply_text": row.reply_text,
            "error": row.error,
        }
    )


@app.get("/health")
async def health() -> dict:
    """Health check endpoint."""
    payload = {
        "status": "ok",
        "service": "herdr-gateway",
        "version": "0.1.0",
    }
    if telegram_watchdog is not None:
        payload["telegram_watchdog"] = telegram_watchdog.stats()
    if pending_updates_watchdog is not None:
        payload["pending_updates_watchdog"] = pending_updates_watchdog.stats()
    return payload


def get_topic_store() -> TopicStore | None:
    return topic_store


def get_forum_service() -> ForumTopicService | None:
    return forum_service


async def register_handlers(application: Application) -> None:
    """Register bot handlers.

    Args:
        application: Telegram application
    """
    # Import handlers here to avoid circular imports
    from .handlers.system import (
        start_command,
        help_command,
        id_command,
        status_command,
    )
    from .handlers.commands import (
        approve_command,
        answer_command,
        budgets_command,
        cancel_command,
        complete_command,
        deny_command,
        exit_command,
        import_command,
        machines_command,
        new_command,
        newbudget_command,
        newproject_command,
        pause_command,
        send_command,
        sessions_command,
        setfolder_command,
        show_command,
        stop_command,
        sync_command,
        transfer_command,
        usage_command,
    )
    from .handlers.wizard import handle_text_input
    from .handlers.callbacks import handle_callback_query, handle_error
    from .handlers.common import audited
    from .forum.commands import handle_forum_command
    from .forum.voice import handle_forum_voice
    from .forum.files import handle_forum_file
    from .forum.binding import handle_topic_created

    # Command handlers
    application.add_handler(CommandHandler("start", audited("start")(start_command)))
    application.add_handler(CommandHandler("help", audited("help")(help_command)))
    application.add_handler(CommandHandler("id", audited("id")(id_command)))
    # Session-topic commands and user-created topics run first.
    application.add_handler(MessageHandler(filters.COMMAND, handle_forum_command), group=-1)
    application.add_handler(MessageHandler(filters.VOICE, handle_forum_voice), group=-1)
    application.add_handler(
        MessageHandler(filters.Document.ALL | filters.PHOTO, handle_forum_file),
        group=-1,
    )
    application.add_handler(
        MessageHandler(filters.StatusUpdate.FORUM_TOPIC_CREATED, handle_topic_created),
        group=-1,
    )
    application.add_handler(CommandHandler("status", audited("status")(status_command)))
    application.add_handler(CommandHandler("machines", audited("machines")(machines_command)))
    application.add_handler(CommandHandler("sessions", sessions_command))
    application.add_handler(CommandHandler("usage", usage_command))
    application.add_handler(CommandHandler("budgets", audited("budgets")(budgets_command)))
    application.add_handler(CommandHandler("show", audited("show")(show_command)))
    application.add_handler(CommandHandler("send", send_command))
    application.add_handler(CommandHandler("pause", audited("pause")(pause_command)))
    application.add_handler(CommandHandler("stop", audited("stop")(stop_command)))
    application.add_handler(CommandHandler("complete", audited("complete")(complete_command)))
    application.add_handler(CommandHandler("sync", audited("sync")(sync_command)))
    application.add_handler(CommandHandler("transfer", audited("transfer")(transfer_command)))
    application.add_handler(CommandHandler("approve", approve_command))
    application.add_handler(CommandHandler("deny", deny_command))
    application.add_handler(CommandHandler("answer", answer_command))
    application.add_handler(CommandHandler("new", audited("new")(new_command)))
    application.add_handler(CommandHandler("newbudget", audited("newbudget")(newbudget_command)))
    application.add_handler(CommandHandler("newproject", audited("newproject")(newproject_command)))
    application.add_handler(CommandHandler("import", audited("import")(import_command)))
    application.add_handler(CommandHandler("setfolder", audited("setfolder")(setfolder_command)))
    application.add_handler(CommandHandler("cancel", audited("cancel")(cancel_command)))
    application.add_handler(CommandHandler("exit", audited("exit")(exit_command)))

    # Callback query handler (для кнопок)
    application.add_handler(CallbackQueryHandler(handle_callback_query))

    # Free-text input for wizards
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input)
    )

    application.add_error_handler(handle_error)

    logger.info("handlers_registered")


def get_config() -> Config:
    """Get config instance.

    Returns:
        Config

    Raises:
        RuntimeError: If config not initialized
    """
    if app_config is None:
        raise RuntimeError("Config not initialized")
    return app_config


def get_bot_app() -> Application:
    """Get bot application instance.

    Returns:
        Bot application

    Raises:
        RuntimeError: If bot app not initialized
    """
    if bot_app is None:
        raise RuntimeError("Bot application not initialized")
    return bot_app


def get_orchestrator() -> OrchestratorClient:
    """Get Orchestrator client instance.

    Returns:
        Orchestrator client

    Raises:
        RuntimeError: If client not initialized
    """
    if orchestrator_client is None:
        raise RuntimeError("Orchestrator client not initialized")
    return orchestrator_client


def get_database() -> Database:
    """Get database instance.

    Returns:
        Database

    Raises:
        RuntimeError: If database not initialized
    """
    if db_instance_ref is None:
        raise RuntimeError("Database not initialized")
    return db_instance_ref


# Alias for convenience
get_db = get_database
