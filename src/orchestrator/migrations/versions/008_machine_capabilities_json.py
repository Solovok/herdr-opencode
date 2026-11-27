"""Align machines.capabilities with the ORM JSON column

Revision ID: 008
Revises: 007
Create Date: 2026-10-26
"""
from alembic import op

revision = '008'
down_revision = '007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE machines SET capabilities = 'null' WHERE capabilities IS NULL OR btrim(capabilities) = ''")
    op.execute("ALTER TABLE machines ALTER COLUMN capabilities TYPE jsonb USING capabilities::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE machines ALTER COLUMN capabilities TYPE text USING capabilities::text")
