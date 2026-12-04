"""Gateway configuration loader."""

import os
import re
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TelegramWebhookConfig(BaseSettings):
    """Webhook configuration."""

    enabled: bool = True
    url: str = ""
    secret_token: str = ""
    max_connections: int = 40
    allowed_updates: list[str] = Field(
        default_factory=lambda: [
            "message",
            "callback_query",
            "forum_topic_created",
            "forum_topic_edited",
            "forum_topic_closed",
            "forum_topic_reopened",
        ]
    )
    drop_pending_updates: bool = False
    listen_host: str = "127.0.0.1"
    listen_port: int = 8443
    cert_path: Optional[str] = None
    key_path: Optional[str] = None

    model_config = SettingsConfigDict(extra="forbid")

    @field_validator("secret_token")
    @classmethod
    def resolve_secret(cls, v: str) -> str:
        """Resolve {file:...} references for the webhook secret."""
        return resolve_file_reference(v) if v else v


class TelegramRateLimitConfig(BaseSettings):
    """Rate limiting configuration."""

    requests_per_minute: int = 30
    burst: int = 10

    model_config = SettingsConfigDict(extra="forbid")


class ForumConfig(BaseSettings):
    """Forum-topic transport configuration."""

    enabled: bool = False
    chat_id: Optional[int] = None
    general_thread_id: Optional[int] = 1
    pin_panel: bool = True

    model_config = SettingsConfigDict(extra="forbid")


class TelegramConfig(BaseSettings):
    """Telegram bot configuration."""

    bot_token: str
    proxy: Optional[str] = Field(
        default=None,
        description="HTTP/SOCKS proxy for api.telegram.org (e.g. http://127.0.0.1:3128)",
    )
    webhook: TelegramWebhookConfig = Field(default_factory=TelegramWebhookConfig)
    whitelist_user_ids: list[int] = Field(default_factory=list)
    whitelist_chat_ids: list[int] = Field(default_factory=list)
    rate_limit: TelegramRateLimitConfig = Field(default_factory=TelegramRateLimitConfig)
    forum: ForumConfig = Field(default_factory=ForumConfig)

    model_config = SettingsConfigDict(extra="forbid")

    @field_validator("bot_token")
    @classmethod
    def resolve_token(cls, v: str) -> str:
        """Resolve {file:...} references."""
        return resolve_file_reference(v)


class OrchestratorRetryConfig(BaseSettings):
    """Retry configuration for Orchestrator API."""

    max_attempts: int = 3
    backoff_factor: float = 2.0

    model_config = SettingsConfigDict(extra="forbid")


class OrchestratorConfig(BaseSettings):
    """Orchestrator API configuration."""

    api_url: str = "http://localhost:8000"
    timeout: int = 30
    retry: OrchestratorRetryConfig = Field(default_factory=OrchestratorRetryConfig)

    model_config = SettingsConfigDict(extra="forbid")


class NotificationTypesConfig(BaseSettings):
    """Notification types configuration."""

    budget_alert: bool = True
    quota_exhausted: bool = True
    session_waiting: bool = True
    session_completed: bool = True
    session_failed: bool = True
    session_transferred: bool = True

    model_config = SettingsConfigDict(extra="forbid")


class SttConfig(BaseSettings):
    """Speech-to-text service configuration."""

    enabled: bool = False
    backend: str = "local"
    local_url: str = "http://127.0.0.1:9005"
    remote_url: str = "http://192.0.2.20:9000"
    # Optional explicit override; kept for older configs.
    service_url: Optional[str] = None
    language: str = "ru"
    transcriber: str = "faster_whisper"
    timeout: int = 60
    max_file_mb: int = 20

    model_config = SettingsConfigDict(extra="forbid")

    @property
    def resolved_service_url(self) -> str:
        if self.service_url:
            return self.service_url
        if self.backend == "remote":
            return self.remote_url
        return self.local_url


class ServerConfig(BaseSettings):
    """HTTP bind address for the gateway (uvicorn)."""

    host: str = "127.0.0.1"
    port: int = 8443

    model_config = SettingsConfigDict(extra="forbid")


class VoiceTargetConfig(BaseSettings):
    """One selectable destination for watch voice messages."""

    id: str
    label: str
    session_id: str

    model_config = SettingsConfigDict(extra="forbid")


class VoiceIngressConfig(BaseSettings):
    """HTTP ingress for the Solovok watch voice agent.

    The watch posts raw 16 kHz mono PCM WAV with a bearer token and an
    ``Idempotency-Key``.  The message is transcribed with the same STT service
    as Telegram voice messages and delivered to one logical session.
    """

    enabled: bool = False
    token: Optional[str] = None
    # Legacy single destination; used when ``targets`` is empty.
    session_id: Optional[str] = None
    # Selectable destinations. One -> send immediately, several -> the watch
    # shows a picker after recording.
    targets: list[VoiceTargetConfig] = Field(default_factory=list)
    default_target: Optional[str] = None
    source: str = "solovok-watch"
    max_bytes: int = 2_000_000
    max_seconds: float = 61.0
    min_seconds: float = 0.2
    # None -> <state.db directory>/voice
    store_dir: Optional[str] = None
    # Where the answer should go later: "session" now; "text" / "voice" later.
    reply_channel: str = "session"

    model_config = SettingsConfigDict(extra="forbid")

    def resolved_targets(self) -> list[VoiceTargetConfig]:
        if self.targets:
            return list(self.targets)
        if self.session_id:
            return [
                VoiceTargetConfig(
                    id="default", label="Агент", session_id=self.session_id
                )
            ]
        return []


class NotificationsConfig(BaseSettings):
    """Notifications configuration."""

    enabled: bool = True
    types: NotificationTypesConfig = Field(default_factory=NotificationTypesConfig)
    throttle_seconds: int = 300

    model_config = SettingsConfigDict(extra="forbid")


class EventPollingConfig(BaseSettings):
    """Event polling configuration."""

    enabled: bool = True
    interval_seconds: int = 2
    batch_size: int = 100
    max_cursor_age_hours: int = 24

    model_config = SettingsConfigDict(extra="forbid")


class LoggingConfig(BaseSettings):
    """Logging configuration."""

    level: str = "INFO"
    format: str = "json"
    file: Optional[str] = "~/.local/share/herdr-gateway/gateway.log"
    redact_secrets: bool = True

    model_config = SettingsConfigDict(extra="forbid")

    @field_validator("file")
    @classmethod
    def expand_path(cls, v: Optional[str]) -> Optional[str]:
        """Expand ~ in path."""
        return str(Path(v).expanduser()) if v else None


class StateConfig(BaseSettings):
    """State storage configuration."""

    storage: str = "sqlite"
    db_path: str = "~/.local/share/herdr-gateway/state.db"

    model_config = SettingsConfigDict(extra="forbid")

    @field_validator("db_path")
    @classmethod
    def expand_path(cls, v: str) -> str:
        """Expand ~ in path."""
        return str(Path(v).expanduser())


class UIConfig(BaseSettings):
    """UI configuration."""

    timezone: str = "Europe/Moscow"
    language: str = "ru"
    date_format: str = "%d.%m.%Y %H:%M"

    model_config = SettingsConfigDict(extra="forbid")


class ArtifactsConfig(BaseSettings):
    """SharedArtifacts browser configuration."""

    enabled: bool = True
    path: str = "~/SharedArtifacts"
    max_history: int = 10

    model_config = SettingsConfigDict(extra="forbid")

    @field_validator("path")
    @classmethod
    def expand_path(cls, v: str) -> str:
        return str(Path(v).expanduser())


class HistoryConfig(BaseSettings):
    """History / deferred restore behaviour."""

    auto_restore: bool = True

    model_config = SettingsConfigDict(extra="forbid")


class StreamingConfig(BaseSettings):
    """Live assistant response streaming in Telegram topics."""

    enabled: bool = True
    edit_interval_seconds: float = 1.5
    active_refresh_seconds: float = 2.0
    reconnect_seconds: float = 3.0
    delivery_wait_seconds: float = 3.0
    # Streaming edits the message opened at the start of the turn, so a long
    # turn buries the answer above later notifications and the topic does not
    # move.  After that many seconds send a short "done" notice with a link.
    final_notice_seconds: float = 120.0

    model_config = SettingsConfigDict(extra="forbid")


class Config(BaseSettings):
    """Gateway configuration."""

    telegram: TelegramConfig
    server: ServerConfig = Field(default_factory=ServerConfig)
    orchestrator: OrchestratorConfig = Field(default_factory=OrchestratorConfig)
    stt: SttConfig = Field(default_factory=SttConfig)
    voice_ingress: VoiceIngressConfig = Field(default_factory=VoiceIngressConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    history: HistoryConfig = Field(default_factory=HistoryConfig)
    streaming: StreamingConfig = Field(default_factory=StreamingConfig)
    event_polling: EventPollingConfig = Field(default_factory=EventPollingConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    state: StateConfig = Field(default_factory=StateConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)

    model_config = SettingsConfigDict(extra="forbid")


def resolve_file_reference(value: str) -> str:
    """Resolve {file:name} reference to file content.

    Args:
        value: Value potentially containing {file:path} reference

    Returns:
        Resolved value (file content or original value)

    Raises:
        FileNotFoundError: If referenced file doesn't exist
    """
    match = re.match(r"\{file:(.+)\}", value)
    if not match:
        return value

    file_path = match.group(1)
    config_dir = Path.home() / ".config" / "herdr-gateway"
    full_path = config_dir / file_path

    if not full_path.exists():
        raise FileNotFoundError(f"Config file reference not found: {full_path}")

    return full_path.read_text().strip()


def load_config(config_path: Optional[Path | str] = None) -> Config:
    """Load configuration from YAML file.

    Args:
        config_path: Path to config file (default: ~/.config/herdr-gateway/config.yaml)

    Returns:
        Loaded configuration

    Raises:
        FileNotFoundError: If config file doesn't exist
    """
    if config_path is None:
        config_path = Path.home() / ".config" / "herdr-gateway" / "config.yaml"
    else:
        config_path = Path(config_path)

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(config_path) as f:
        data = yaml.safe_load(f)

    return Config(**data)
