"""Add working directory to projects

Revision ID: 007
Revises: 006
Create Date: 2026-10-26
"""
from alembic import op
import sqlalchemy as sa

revision = '007'
down_revision = '006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('working_dir', sa.String(length=512), nullable=True))


def downgrade() -> None:
    op.drop_column('projects', 'working_dir')
