"""Align JSON columns with the ORM models

Revision ID: 006
Revises: 005
Create Date: 2026-10-26

The original schema declared several columns as TEXT while the SQLAlchemy
models use JSON. On PostgreSQL that produced string values such as "null"
instead of JSON null and broke response serialization.
"""
from alembic import op

revision = '006'
down_revision = '005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE projects SET allowed_tools = 'null' WHERE allowed_tools IS NULL OR btrim(allowed_tools) = ''")
    op.execute("ALTER TABLE projects ALTER COLUMN allowed_tools TYPE jsonb USING allowed_tools::jsonb")

    op.execute("UPDATE events SET payload = '{}' WHERE payload IS NULL OR btrim(payload) = ''")
    op.execute("ALTER TABLE events ALTER COLUMN payload TYPE jsonb USING payload::jsonb")

    op.execute("UPDATE audit_records SET details = 'null' WHERE details IS NOT NULL AND btrim(details) = ''")
    op.execute("ALTER TABLE audit_records ALTER COLUMN details TYPE jsonb USING details::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE audit_records ALTER COLUMN details TYPE text USING details::text")
    op.execute("ALTER TABLE events ALTER COLUMN payload TYPE text USING payload::text")
    op.execute("ALTER TABLE projects ALTER COLUMN allowed_tools TYPE text USING allowed_tools::text")
