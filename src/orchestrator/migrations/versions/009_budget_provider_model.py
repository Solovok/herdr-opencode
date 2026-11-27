"""Add provider/model budget scopes

Revision ID: 009
Revises: 008
Create Date: 2026-10-26
"""
from alembic import op
import sqlalchemy as sa

revision = '009'
down_revision = '008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE budgettype ADD VALUE IF NOT EXISTS 'provider'")
    op.execute("ALTER TYPE budgettype ADD VALUE IF NOT EXISTS 'model'")

    op.add_column('budgets', sa.Column('provider_id', sa.String(length=64), nullable=True))
    op.add_column('budgets', sa.Column('model_id', sa.String(length=128), nullable=True))
    op.create_foreign_key(
        'budgets_provider_id_fkey',
        'budgets',
        'providers',
        ['provider_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_index('ix_budgets_provider_id', 'budgets', ['provider_id'])
    op.create_index('ix_budgets_model_id', 'budgets', ['model_id'])


def downgrade() -> None:
    op.drop_index('ix_budgets_model_id', table_name='budgets')
    op.drop_index('ix_budgets_provider_id', table_name='budgets')
    op.drop_constraint('budgets_provider_id_fkey', 'budgets', type_='foreignkey')
    op.drop_column('budgets', 'model_id')
    op.drop_column('budgets', 'provider_id')
