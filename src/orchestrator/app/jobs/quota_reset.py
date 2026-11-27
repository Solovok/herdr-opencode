"""Background job for automatic quota resets."""

import logging
from datetime import datetime, timedelta
from typing import List

from sqlalchemy.orm import Session
from app.db.session import SessionLocal
from app.models.providers import Account, QuotaPeriod
from app.services.usage_service import UsageService

logger = logging.getLogger(__name__)


class QuotaResetJob:
    """Background job to reset quotas based on their schedule."""

    def __init__(self):
        self.logger = logger

    def run(self):
        """Run the quota reset job."""
        self.logger.info("Starting quota reset job")

        db = SessionLocal()
        try:
            accounts_to_reset = self._find_accounts_needing_reset(db)

            if not accounts_to_reset:
                self.logger.info("No accounts need quota reset at this time")
                return

            self.logger.info(f"Found {len(accounts_to_reset)} accounts needing quota reset")

            service = UsageService(db)

            for account in accounts_to_reset:
                try:
                    self._reset_account_quota(service, account)
                except Exception as e:
                    self.logger.error(
                        f"Failed to reset quota for account {account.id}: {e}",
                        exc_info=True
                    )

            self.logger.info("Quota reset job completed")

        except Exception as e:
            self.logger.error(f"Quota reset job failed: {e}", exc_info=True)
        finally:
            db.close()

    def _find_accounts_needing_reset(self, db: Session) -> List[Account]:
        """Find accounts whose quota needs to be reset."""
        now = datetime.utcnow()

        # Find accounts where:
        # 1. They have a quota (quota_type != NONE)
        # 2. They have a quota_reset_at time that has passed
        accounts = db.query(Account).filter(
            Account.quota_reset_at.isnot(None),
            Account.quota_reset_at <= now
        ).all()

        return accounts

    def _reset_account_quota(self, service: UsageService, account: Account):
        """Reset quota for a single account."""
        self.logger.info(
            f"Resetting quota for account {account.id} "
            f"(type: {account.quota_type}, period: {account.quota_period})"
        )

        # Get current usage before reset
        quota_status = service.get_quota_status(account.id)

        if quota_status:
            self.logger.info(
                f"Account {account.id} usage before reset: "
                f"{quota_status.quota_used:,} / {quota_status.quota_limit:,} "
                f"({quota_status.percent_used}%)"
            )

        # Perform reset
        reset = service.reset_quota(account.id)

        self.logger.info(
            f"Successfully reset quota for account {account.id} at {reset.reset_at}"
        )


def run_quota_reset_job():
    """Entry point for running the quota reset job."""
    job = QuotaResetJob()
    job.run()


if __name__ == "__main__":
    # Setup logging for standalone execution
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    run_quota_reset_job()
