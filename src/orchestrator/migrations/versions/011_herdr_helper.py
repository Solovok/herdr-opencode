"""Add Herdr helper and pane metadata

Revision ID: 011
Revises: 010
Create Date: 2026-10-27
"""
from alembic import op
import sqlalchemy as sa

revision = '011'
down_revision = '010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('machines', sa.Column('helper_api_url', sa.String(length=512), nullable=True))
    op.add_column('machines', sa.Column('helper_credential_type', sa.String(length=32), nullable=True))
    op.add_column('machines', sa.Column('helper_credential_key', sa.String(length=255), nullable=True))
    op.add_column('logical_sessions', sa.Column('herdr_workspace_id', sa.String(length=64), nullable=True))
    op.add_column('logical_sessions', sa.Column('herdr_pane_id', sa.String(length=64), nullable=True))
    op.add_column('logical_sessions', sa.Column('herdr_machine_id', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('logical_sessions', 'herdr_machine_id')
    op.drop_column('logical_sessions', 'herdr_pane_id')
    op.drop_column('logical_sessions', 'herdr_workspace_id')
    op.drop_column('machines', 'helper_credential_key')
    op.drop_column('machines', 'helper_credential_type')
    op.drop_column('machines', 'helper_api_url')
