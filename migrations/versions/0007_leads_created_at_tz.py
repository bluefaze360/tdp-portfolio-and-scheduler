"""Store leads.created_at with a time zone, like the other tables.

It was a plain timestamp filled by now(), i.e. the database server's local
time with no offset, so the dashboard couldn't show it correctly. Existing
values are read in the server's own time zone, which is what now() used.

Revision ID: 0007_leads_created_at_tz
Revises: 0006_admin_users
Create Date: 2026-12-13
"""
from alembic import op


revision = "0007_leads_created_at_tz"
down_revision = "0006_admin_users"
branch_labels = None
depends_on = None


def upgrade():
    # SQLite (tests) has no timestamp types to convert.
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE leads ALTER COLUMN created_at TYPE timestamptz "
            "USING created_at AT TIME ZONE current_setting('TimeZone')"
        )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE leads ALTER COLUMN created_at TYPE timestamp "
            "USING created_at AT TIME ZONE current_setting('TimeZone')"
        )
