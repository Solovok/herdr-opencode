"""Runtime control columns and session message/permission tables

Revision ID: 005
Revises: 004
Create Date: 2026-10-26

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '005'
down_revision = '004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('machines', sa.Column('runtime_api_url', sa.String(length=512), nullable=True))
    op.add_column('machines', sa.Column('runtime_credential_type', sa.String(length=32), nullable=True))
    op.add_column('machines', sa.Column('runtime_credential_key', sa.String(length=255), nullable=True))

    op.add_column('logical_sessions', sa.Column('working_dir', sa.String(length=512), nullable=True))
    op.add_column('logical_sessions', sa.Column('runtime_last_message_id', sa.String(length=128), nullable=True))

    op.create_table(
        'session_messages',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('logical_session_id', sa.String(length=64), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('runtime_message_id', sa.String(length=128), nullable=True),
        sa.Column('source', sa.String(length=32), nullable=False, server_default='runtime'),
        sa.Column('extra', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['logical_session_id'], ['logical_sessions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('logical_session_id', 'runtime_message_id', name='uq_session_message_runtime'),
    )
    op.create_index('ix_session_messages_logical_session_id', 'session_messages', ['logical_session_id'])
    op.create_index('ix_session_messages_runtime_message_id', 'session_messages', ['runtime_message_id'])

    op.create_table(
        'permission_requests',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('logical_session_id', sa.String(length=64), nullable=False),
        sa.Column('runtime_permission_id', sa.String(length=128), nullable=False),
        sa.Column('action', sa.String(length=255), nullable=False),
        sa.Column('resources', sa.JSON(), nullable=True),
        sa.Column('extra', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='pending'),
        sa.Column('request_id', sa.String(length=128), nullable=True),
        sa.Column('requested_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decided_by', sa.String(length=128), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['logical_session_id'], ['logical_sessions.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('logical_session_id', 'runtime_permission_id', name='uq_permission_runtime'),
    )
    op.create_index('ix_permission_requests_logical_session_id', 'permission_requests', ['logical_session_id'])
    op.create_index('ix_permission_requests_runtime_permission_id', 'permission_requests', ['runtime_permission_id'])
    op.create_index('ix_permission_requests_status', 'permission_requests', ['status'])
    op.create_index('ix_permission_requests_request_id', 'permission_requests', ['request_id'])


def downgrade() -> None:
    op.drop_index('ix_permission_requests_request_id', table_name='permission_requests')
    op.drop_index('ix_permission_requests_status', table_name='permission_requests')
    op.drop_index('ix_permission_requests_runtime_permission_id', table_name='permission_requests')
    op.drop_index('ix_permission_requests_logical_session_id', table_name='permission_requests')
    op.drop_table('permission_requests')

    op.drop_index('ix_session_messages_runtime_message_id', table_name='session_messages')
    op.drop_index('ix_session_messages_logical_session_id', table_name='session_messages')
    op.drop_table('session_messages')

    op.drop_column('logical_sessions', 'runtime_last_message_id')
    op.drop_column('logical_sessions', 'working_dir')

    op.drop_column('machines', 'runtime_credential_key')
    op.drop_column('machines', 'runtime_credential_type')
    op.drop_column('machines', 'runtime_api_url')
