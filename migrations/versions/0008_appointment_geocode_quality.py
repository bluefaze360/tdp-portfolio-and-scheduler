"""Store Google's formatted address and whether the map pin is approximate.

Revision ID: 0008_appointment_geocode_quality
Revises: 0007_leads_created_at_tz
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa


revision = "0008_appointment_geocode_quality"
down_revision = "0007_leads_created_at_tz"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.add_column(sa.Column("geocoded_address", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("geocode_approximate", sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.drop_column("geocode_approximate")
        batch_op.drop_column("geocoded_address")
