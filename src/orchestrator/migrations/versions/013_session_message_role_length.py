"""Increase session message role column length

OpenCode emits event-derived roles such as ``location-switched`` (17 chars),
which do not fit into ``varchar(16)`` and abort the sync transaction.

Revision ID: 013
Revises: 012
Create Date: 2026-10-30
"""
from alembic import op
import sqlalchemy as sa

revision = '013'
down_revision = '012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        'session_messages',
        'role',
        existing_type=sa.String(length=16),
        type_=sa.String(length=64),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        'session_messages',
        'role',
        existing_type=sa.String(length=64),
        type_=sa.String(length=16),
        existing_nullable=False,
    )
