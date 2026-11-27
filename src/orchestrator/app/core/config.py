from pydantic_settings import BaseSettings
from pydantic import ConfigDict
from typing import Optional


class Settings(BaseSettings):
    """Application settings loaded from environment."""
    model_config = ConfigDict(env_file=".env", case_sensitive=False)

    # Database
    database_url: str = "sqlite:///./test.db"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    reload: bool = False

    # Security
    secret_key: str = "test-secret-key-do-not-use-in-production"

    # Runtime polling
    runtime_sync_interval_seconds: int = 3
    runtime_sync_timeout_seconds: float = 8.0
    runtime_read_timeout_seconds: float = 5.0
    runtime_sync_cooldown_seconds: float = 60.0
    runtime_sync_concurrency: int = 8

    # Portable session snapshots (archive/history)
    snapshots_dir: str = "~/.local/share/herdr-orchestrator/snapshots"

    # Files exchanged with the owner through Telegram
    files_dir: str = "~/.local/share/herdr-orchestrator/files"
    files_local_machine_id: str = "desktop"
    files_max_inbox_mb: int = 20
    files_max_outbox_mb: int = 50
    files_token_ttl_seconds: int = 3600

    # Deferred restore (archive now, restore when the target appears)
    deferred_restore_interval_seconds: int = 30
    deferred_restore_auto: bool = True
    deferred_restore_retry_seconds: int = 900
    deferred_restore_target_retry_seconds: int = 60
    deferred_restore_ttl_days: int = 30

    # Fallback git fetch over SSH from the source machine when origin does not
    # have the source commit (local-only repos or unpushed commits).
    git_ssh_user: str = ""

    # Restore OpenCode inside Herdr panes after a reboot.
    session_recover_enabled: bool = True
    session_recover_interval_seconds: int = 30
    session_recover_retry_seconds: int = 60
    pane_sync_interval_seconds: int = 3


settings = Settings()
