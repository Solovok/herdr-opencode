"""Add transfer metadata fields to sessions

Revision ID: 3b38169be14a
Revises: 001
Create Date: 2026-10-22 15:46:40.701816

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '3b38169be14a'
down_revision = '001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add transfer metadata fields to logical_sessions
    op.add_column('logical_sessions', sa.Column('transfer_id', sa.String(length=128), nullable=True))
    op.add_column('logical_sessions', sa.Column('transfer_target', sa.String(length=64), nullable=True))
    op.add_column('logical_sessions', sa.Column('transfer_initiator', sa.String(length=64), nullable=True))
    op.add_column('logical_sessions', sa.Column('transfer_start_time', sa.String(length=64), nullable=True))


def downgrade() -> None:
    # Remove transfer metadata fields
    op.drop_column('logical_sessions', 'transfer_start_time')
    op.drop_column('logical_sessions', 'transfer_initiator')
    op.drop_column('logical_sessions', 'transfer_target')
    op.drop_column('logical_sessions', 'transfer_id')
