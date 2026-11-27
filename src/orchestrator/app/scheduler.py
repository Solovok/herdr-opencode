"""Background job scheduler using APScheduler."""

import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from datetime import datetime, timedelta

from app.jobs.quota_reset import run_quota_reset_job
from app.jobs.runtime_sync import run_runtime_sync_job
from app.jobs.pane_sync import run_pane_sync_job
from app.jobs.deferred_restore import run_deferred_restore_job
from app.jobs.session_recover import run_session_recover_job
from app.core.config import settings

logger = logging.getLogger(__name__)


class JobScheduler:
    """Manages background jobs using APScheduler."""

    def __init__(self):
        self.scheduler = BackgroundScheduler()
        self.logger = logger

    def start(self):
        """Start the scheduler and register jobs."""
        self.logger.info("Starting job scheduler")

        # Run quota reset job every hour
        self.scheduler.add_job(
            run_quota_reset_job,
            trigger=IntervalTrigger(hours=1),
            id='quota_reset_job',
            name='Quota Reset Job',
            replace_existing=True,
            next_run_time=datetime.now()  # Run immediately on startup
        )

        self.scheduler.add_job(
            run_runtime_sync_job,
            trigger=IntervalTrigger(seconds=settings.runtime_sync_interval_seconds),
            id='runtime_sync_job',
            name='Runtime Sync Job',
            replace_existing=True,
            next_run_time=datetime.now(),
        )

        self.scheduler.add_job(
            run_pane_sync_job,
            trigger=IntervalTrigger(seconds=settings.pane_sync_interval_seconds),
            id='pane_sync_job',
            name='Pane Session Sync Job',
            replace_existing=True,
            next_run_time=datetime.now(),
        )

        self.scheduler.add_job(
            run_deferred_restore_job,
            trigger=IntervalTrigger(
                seconds=settings.deferred_restore_interval_seconds
            ),
            id='deferred_restore_job',
            name='Deferred Restore Job',
            replace_existing=True,
            next_run_time=datetime.now(),
        )

        if settings.session_recover_enabled:
            self.scheduler.add_job(
                run_session_recover_job,
                trigger=IntervalTrigger(
                    seconds=settings.session_recover_interval_seconds
                ),
                id='session_recover_job',
                name='Session Pane Recovery Job',
                replace_existing=True,
                next_run_time=datetime.now() + timedelta(seconds=10),
            )

        self.scheduler.start()
        self.logger.info("Job scheduler started successfully")

    def stop(self):
        """Stop the scheduler."""
        self.logger.info("Stopping job scheduler")
        self.scheduler.shutdown()
        self.logger.info("Job scheduler stopped")

    def get_jobs(self):
        """Get list of scheduled jobs."""
        return self.scheduler.get_jobs()


# Global scheduler instance
_scheduler = None


def get_scheduler() -> JobScheduler:
    """Get or create the global scheduler instance."""
    global _scheduler
    if _scheduler is None:
        _scheduler = JobScheduler()
    return _scheduler


def start_scheduler():
    """Start the global scheduler."""
    scheduler = get_scheduler()
    scheduler.start()


def stop_scheduler():
    """Stop the global scheduler."""
    scheduler = get_scheduler()
    scheduler.stop()
