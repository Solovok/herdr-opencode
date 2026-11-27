"""Initial schema

Revision ID: 001
Revises:
Create Date: 2026-10-22

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum type with IF NOT EXISTS
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE sessionstatus AS ENUM (
                'created', 'ready', 'running', 'waiting_user', 'waiting_permission',
                'paused', 'completed', 'failed', 'cancelled',
                'transfer_preparing', 'transfer_validating', 'transfer_committed'
            );
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Projects table
    op.create_table(
        'projects',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('repo_url', sa.String(512), nullable=False),
        sa.Column('default_branch', sa.String(128), default='main'),
        sa.Column('working_dir_policy', sa.Text()),
        sa.Column('allowed_tools', sa.Text()),
        sa.Column('instructions', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Machines table
    op.create_table(
        'machines',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('platform', sa.String(64)),
        sa.Column('capabilities', sa.Text()),
        sa.Column('online_status', sa.Boolean(), default=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Logical sessions table
    op.create_table(
        'logical_sessions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('project_id', sa.String(64), sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('owner_machine_id', sa.String(64), sa.ForeignKey('machines.id'), nullable=False),
        sa.Column('lease_epoch', sa.Integer(), nullable=False, default=0),
        sa.Column('runtime_type', sa.String(64)),
        sa.Column('runtime_session_id', sa.String(128)),
        sa.Column('backend_id', sa.String(64)),
        sa.Column('provider_id', sa.String(64)),
        sa.Column('account_id', sa.String(64)),
        sa.Column('model_id', sa.String(128)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
        sa.Column('last_heartbeat_at', sa.DateTime(timezone=True)),
        sa.Column('completed_at', sa.DateTime(timezone=True)),
    )

    # Add status column separately using raw SQL to reference existing type
    op.execute("""
        ALTER TABLE logical_sessions
        ADD COLUMN status sessionstatus NOT NULL DEFAULT 'created'
    """)

    op.create_index('ix_sessions_project_id', 'logical_sessions', ['project_id'])
    op.create_index('ix_sessions_owner_machine_id', 'logical_sessions', ['owner_machine_id'])
    op.create_index('ix_sessions_status', 'logical_sessions', ['status'])

    # Events table (transactional outbox)
    op.create_table(
        'events',
        sa.Column('event_id', sa.String(64), primary_key=True),
        sa.Column('logical_session_id', sa.String(64), sa.ForeignKey('logical_sessions.id'), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('event_type', sa.String(128), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False),
        sa.Column('timestamp', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_index('ix_events_session_sequence', 'events', ['logical_session_id', 'sequence'])
    op.create_unique_constraint('uq_events_session_sequence', 'events', ['logical_session_id', 'sequence'])

    # Audit records table
    op.create_table(
        'audit_records',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('logical_session_id', sa.String(64), sa.ForeignKey('logical_sessions.id')),
        sa.Column('action_type', sa.String(128), nullable=False),
        sa.Column('actor', sa.String(255)),
        sa.Column('details', sa.Text()),
        sa.Column('timestamp', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_index('ix_audit_session_id', 'audit_records', ['logical_session_id'])
    op.create_index('ix_audit_timestamp', 'audit_records', ['timestamp'])


def downgrade() -> None:
    op.drop_table('audit_records')
    op.drop_table('events')
    op.drop_table('logical_sessions')
    op.drop_table('machines')
    op.drop_table('projects')

    op.execute('DROP TYPE IF EXISTS sessionstatus;')
