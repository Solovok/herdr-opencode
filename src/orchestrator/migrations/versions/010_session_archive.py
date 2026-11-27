"""Add session archival timestamp

Revision ID: 010
Revises: 009
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa

revision = '010'
down_revision = '009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'logical_sessions',
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_logical_sessions_archived_at',
        'logical_sessions',
        ['archived_at'],
    )


def downgrade() -> None:
    op.drop_index('ix_logical_sessions_archived_at', table_name='logical_sessions')
    op.drop_column('logical_sessions', 'archived_at')
