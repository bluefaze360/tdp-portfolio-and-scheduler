"""Add google_event_id to appointments for Google Calendar sync.

Revision ID: 0005_appointment_calendar_event
Revises: 0004_appointment_location
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_appointment_calendar_event"
down_revision = "0004_appointment_location"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.add_column(sa.Column("google_event_id", sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.drop_column("google_event_id")
