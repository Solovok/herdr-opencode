"""Add deferred restore intents

Revision ID: 015
Revises: 014
Create Date: 2026-11-01
"""
from alembic import op
import sqlalchemy as sa

revision = '015'
down_revision = '014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'deferred_restores',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column(
            'logical_session_id',
            sa.String(length=64),
            sa.ForeignKey('logical_sessions.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column(
            'snapshot_id',
            sa.String(length=64),
            sa.ForeignKey('session_snapshots.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('target_machine_id', sa.String(length=64), nullable=False),
        sa.Column('target_dir', sa.String(length=512)),
        sa.Column('state', sa.String(length=16), server_default='pending', nullable=False),
        sa.Column('auto_restore', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('requested_by', sa.String(length=64)),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('last_error', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True)),
        sa.Column('completed_at', sa.DateTime(timezone=True)),
        sa.Column('cancelled_at', sa.DateTime(timezone=True)),
    )
    op.create_index(
        'ix_deferred_restores_logical_session_id',
        'deferred_restores',
        ['logical_session_id'],
    )
    op.create_index(
        'ix_deferred_restores_state',
        'deferred_restores',
        ['state'],
    )
    op.create_index(
        'ix_deferred_restores_next_attempt_at',
        'deferred_restores',
        ['next_attempt_at'],
    )


def downgrade() -> None:
    op.drop_index('ix_deferred_restores_next_attempt_at', table_name='deferred_restores')
    op.drop_index('ix_deferred_restores_state', table_name='deferred_restores')
    op.drop_index('ix_deferred_restores_logical_session_id', table_name='deferred_restores')
    op.drop_table('deferred_restores')
