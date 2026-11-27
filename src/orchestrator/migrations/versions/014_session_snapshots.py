"""Add portable session snapshots and restore generations

Revision ID: 014
Revises: 013
Create Date: 2026-10-31
"""
from alembic import op
import sqlalchemy as sa

revision = '014'
down_revision = '013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'logical_sessions',
        sa.Column('generation', sa.Integer(), server_default='1', nullable=False),
    )
    op.add_column(
        'logical_sessions',
        sa.Column('restored_from_snapshot_id', sa.String(length=64), nullable=True),
    )

    op.create_table(
        'session_snapshots',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column(
            'logical_session_id',
            sa.String(length=64),
            sa.ForeignKey('logical_sessions.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
        ),
        sa.Column('created_by', sa.String(length=64)),
        sa.Column('source_machine_id', sa.String(length=64)),
        sa.Column('source_runtime_session_id', sa.String(length=128)),
        sa.Column('project_id', sa.String(length=64)),
        sa.Column('working_dir', sa.String(length=512)),
        sa.Column('git_branch', sa.String(length=255)),
        sa.Column('git_commit', sa.String(length=64)),
        sa.Column('git_dirty', sa.Boolean(), server_default=sa.text('false')),
        sa.Column('model_id', sa.String(length=128)),
        sa.Column('provider_id', sa.String(length=64)),
        sa.Column('format_version', sa.Integer(), server_default='1'),
        sa.Column('fidelity', sa.String(length=16), server_default='full'),
        sa.Column('message_count', sa.Integer(), server_default='0'),
        sa.Column('size_bytes', sa.BigInteger(), server_default='0'),
        sa.Column('sha256', sa.String(length=64)),
        sa.Column('artifact_path', sa.String(length=1024)),
        sa.Column('secrets_redacted', sa.Integer(), server_default='0'),
        sa.Column('vault_ref', sa.JSON()),
    )
    op.create_index(
        'ix_session_snapshots_logical_session_id',
        'session_snapshots',
        ['logical_session_id'],
    )


def downgrade() -> None:
    op.drop_index(
        'ix_session_snapshots_logical_session_id',
        table_name='session_snapshots',
    )
    op.drop_table('session_snapshots')
    op.drop_column('logical_sessions', 'restored_from_snapshot_id')
    op.drop_column('logical_sessions', 'generation')
