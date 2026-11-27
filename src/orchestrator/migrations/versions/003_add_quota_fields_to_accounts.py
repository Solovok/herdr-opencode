"""Add quota fields to accounts

Revision ID: 003
Revises: 002
Create Date: 2026-10-24

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '003'
down_revision = '002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum types for quota management
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE quotatype AS ENUM ('tokens', 'requests', 'none');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE quotaperiod AS ENUM ('hourly', 'daily', 'weekly', 'monthly', 'lifetime');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE pricingtype AS ENUM ('free', 'paid', 'mixed');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Add quota fields to accounts table
    op.execute("""
        ALTER TABLE accounts
        ADD COLUMN quota_type quotatype DEFAULT 'none',
        ADD COLUMN quota_tokens_limit INTEGER,
        ADD COLUMN quota_requests_limit INTEGER,
        ADD COLUMN quota_period quotaperiod,
        ADD COLUMN quota_reset_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN pricing_type pricingtype DEFAULT 'paid' NOT NULL
    """)

    # Create index for quota_reset_at to efficiently find accounts needing reset
    op.create_index('ix_accounts_quota_reset_at', 'accounts', ['quota_reset_at'])


def downgrade() -> None:
    # Drop index
    op.drop_index('ix_accounts_quota_reset_at')

    # Drop columns
    op.execute("""
        ALTER TABLE accounts
        DROP COLUMN IF EXISTS pricing_type,
        DROP COLUMN IF EXISTS quota_reset_at,
        DROP COLUMN IF EXISTS quota_period,
        DROP COLUMN IF EXISTS quota_requests_limit,
        DROP COLUMN IF EXISTS quota_tokens_limit,
        DROP COLUMN IF EXISTS quota_type
    """)

    # Drop enum types
    op.execute('DROP TYPE IF EXISTS pricingtype')
    op.execute('DROP TYPE IF EXISTS quotaperiod')
    op.execute('DROP TYPE IF EXISTS quotatype')
