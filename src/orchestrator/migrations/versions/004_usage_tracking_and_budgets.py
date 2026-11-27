"""Usage tracking and budgets tables

Revision ID: 004
Revises: 003
Create Date: 2026-10-24

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '004'
down_revision = '003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum types
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE usagesource AS ENUM (
                'official_api',
                'runtime_metadata',
                'local_estimate',
                'manual',
                'free_tier',
                'unknown'
            );
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE confidencestatus AS ENUM (
                'reported',
                'estimated',
                'partial',
                'unknown',
                'stale'
            );
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE budgettype AS ENUM ('global', 'project', 'session', 'account');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE resourcetype AS ENUM ('cost', 'tokens', 'requests');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE thresholdtype AS ENUM ('soft', 'hard');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Usage records table
    op.create_table(
        'usage_records',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('session_id', sa.String(64), sa.ForeignKey('logical_sessions.id', ondelete='CASCADE')),
        sa.Column('project_id', sa.String(64), sa.ForeignKey('projects.id', ondelete='SET NULL')),
        sa.Column('provider_id', sa.String(64), sa.ForeignKey('providers.id', ondelete='SET NULL')),
        sa.Column('account_id', sa.String(64), sa.ForeignKey('accounts.id', ondelete='SET NULL')),
        sa.Column('model_id', sa.String(128)),

        # Token counts
        sa.Column('tokens_input', sa.Integer),
        sa.Column('tokens_output', sa.Integer),
        sa.Column('tokens_cached', sa.Integer),
        sa.Column('tokens_reasoning', sa.Integer),
        sa.Column('requests_count', sa.Integer, default=1),

        # Cost
        sa.Column('cost_amount', postgresql.NUMERIC(precision=12, scale=6)),
        sa.Column('currency', sa.String(3)),

        # Metadata
        sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # Add source and confidence_status columns using raw SQL
    op.execute("""
        ALTER TABLE usage_records
        ADD COLUMN source usagesource NOT NULL DEFAULT 'unknown',
        ADD COLUMN confidence_status confidencestatus NOT NULL DEFAULT 'unknown'
    """)

    # Budgets table
    op.create_table(
        'budgets',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text),

        # Period (day/week/month/lifetime)
        sa.Column('period', sa.String(16), nullable=False),
        sa.Column('period_start', sa.DateTime(timezone=True)),
        sa.Column('period_end', sa.DateTime(timezone=True)),

        # Limits
        sa.Column('limit_amount', postgresql.NUMERIC(precision=12, scale=2), nullable=False),
        sa.Column('currency', sa.String(3)),  # nullable for tokens/requests

        # Thresholds (percentages)
        sa.Column('soft_threshold_percent', sa.Integer, default=80),
        sa.Column('hard_threshold_percent', sa.Integer, default=100),

        # Applies to (nullable - global if all null)
        sa.Column('project_id', sa.String(64), sa.ForeignKey('projects.id', ondelete='CASCADE')),
        sa.Column('account_id', sa.String(64), sa.ForeignKey('accounts.id', ondelete='CASCADE')),
        sa.Column('session_id', sa.String(64), sa.ForeignKey('logical_sessions.id', ondelete='CASCADE')),

        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Add budget_type and resource_type columns
    op.execute("""
        ALTER TABLE budgets
        ADD COLUMN budget_type budgettype NOT NULL,
        ADD COLUMN resource_type resourcetype NOT NULL
    """)

    # Budget alerts table
    op.create_table(
        'budget_alerts',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('budget_id', sa.String(64), sa.ForeignKey('budgets.id', ondelete='CASCADE'), nullable=False),

        sa.Column('spent_amount', postgresql.NUMERIC(precision=12, scale=2), nullable=False),
        sa.Column('limit_amount', postgresql.NUMERIC(precision=12, scale=2), nullable=False),
        sa.Column('percent_used', sa.Integer),

        sa.Column('triggered_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # Add threshold_type column
    op.execute("""
        ALTER TABLE budget_alerts
        ADD COLUMN threshold_type thresholdtype NOT NULL
    """)

    # Quota resets table (audit log for quota resets)
    op.create_table(
        'quota_resets',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('account_id', sa.String(64), sa.ForeignKey('accounts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('reset_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tokens_used_before_reset', sa.Integer),
        sa.Column('requests_used_before_reset', sa.Integer),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # Create indexes
    op.create_index('ix_usage_records_session_id', 'usage_records', ['session_id'])
    op.create_index('ix_usage_records_account_id', 'usage_records', ['account_id'])
    op.create_index('ix_usage_records_observed_at', 'usage_records', ['observed_at'])
    op.create_index('ix_budgets_budget_type', 'budgets', ['budget_type'])
    op.create_index('ix_budgets_is_active', 'budgets', ['is_active'])
    op.create_index('ix_budget_alerts_budget_id', 'budget_alerts', ['budget_id'])
    op.create_index('ix_budget_alerts_triggered_at', 'budget_alerts', ['triggered_at'])
    op.create_index('ix_quota_resets_account_id', 'quota_resets', ['account_id'])
    op.create_index('ix_quota_resets_reset_at', 'quota_resets', ['reset_at'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_quota_resets_reset_at')
    op.drop_index('ix_quota_resets_account_id')
    op.drop_index('ix_budget_alerts_triggered_at')
    op.drop_index('ix_budget_alerts_budget_id')
    op.drop_index('ix_budgets_is_active')
    op.drop_index('ix_budgets_budget_type')
    op.drop_index('ix_usage_records_observed_at')
    op.drop_index('ix_usage_records_account_id')
    op.drop_index('ix_usage_records_session_id')

    # Drop tables
    op.drop_table('quota_resets')
    op.drop_table('budget_alerts')
    op.drop_table('budgets')
    op.drop_table('usage_records')

    # Drop enum types
    op.execute('DROP TYPE IF EXISTS thresholdtype')
    op.execute('DROP TYPE IF EXISTS resourcetype')
    op.execute('DROP TYPE IF EXISTS budgettype')
    op.execute('DROP TYPE IF EXISTS confidencestatus')
    op.execute('DROP TYPE IF EXISTS usagesource')
