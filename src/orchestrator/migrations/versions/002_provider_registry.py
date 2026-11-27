"""Provider Registry schema

Revision ID: 002
Revises: 3b38169be14a
Create Date: 2026-10-23

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '002'
down_revision = '3b38169be14a'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum types
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE backendtype AS ENUM ('api', 'subscription_cli');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE accountstatustype AS ENUM ('active', 'paused', 'exhausted', 'invalid', 'unknown');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Providers table
    op.create_table(
        'providers',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('name', sa.String(128), nullable=False),
        sa.Column('display_name', sa.String(255), nullable=False),
        sa.Column('auth_method', sa.String(64), nullable=False),
        sa.Column('base_url', sa.String(512), nullable=True),
        sa.Column('docs_url', sa.String(512), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Backends table (without backend_type column initially)
    op.create_table(
        'backends',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('provider_id', sa.String(64), sa.ForeignKey('providers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(128), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('supports_streaming', sa.Boolean(), default=True),
        sa.Column('supports_tools', sa.Boolean(), default=True),
        sa.Column('supports_vision', sa.Boolean(), default=False),
        sa.Column('config', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Add backend_type column using raw SQL to reference existing type
    op.execute("""
        ALTER TABLE backends
        ADD COLUMN backend_type backendtype NOT NULL
    """)

    # Accounts table
    op.create_table(
        'accounts',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('provider_id', sa.String(64), sa.ForeignKey('providers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('backend_id', sa.String(64), sa.ForeignKey('backends.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('label', sa.String(255), nullable=False),
        sa.Column('is_active', sa.Boolean(), default=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), onupdate=sa.func.now()),
    )

    # Credential references table
    op.create_table(
        'credential_refs',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('account_id', sa.String(64), sa.ForeignKey('accounts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('storage_type', sa.String(64), nullable=False),
        sa.Column('storage_key', sa.String(512), nullable=False),
        sa.Column('hint', sa.String(128), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=True),
    )

    # Create indexes
    op.create_index('ix_backends_provider_id', 'backends', ['provider_id'])
    op.create_index('ix_accounts_provider_id', 'accounts', ['provider_id'])
    op.create_index('ix_accounts_backend_id', 'accounts', ['backend_id'])
    op.create_index('ix_accounts_is_active', 'accounts', ['is_active'])
    op.create_index('ix_credential_refs_account_id', 'credential_refs', ['account_id'])
    op.create_unique_constraint('uq_credential_refs_storage', 'credential_refs', ['storage_type', 'storage_key'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_credential_refs_account_id')
    op.drop_index('ix_accounts_is_active')
    op.drop_index('ix_accounts_backend_id')
    op.drop_index('ix_accounts_provider_id')
    op.drop_index('ix_backends_provider_id')

    # Drop tables
    op.drop_table('credential_refs')
    op.drop_table('accounts')
    op.drop_table('backends')
    op.drop_table('providers')

    # Drop enum types
    op.execute('DROP TYPE IF EXISTS accountstatustype')
    op.execute('DROP TYPE IF EXISTS backendtype')
