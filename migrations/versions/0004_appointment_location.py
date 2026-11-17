"""Add job-site address and geocoded lat/lng to appointments.

Revision ID: 0004_appointment_location
Revises: 0003_notifications
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_appointment_location"
down_revision = "0003_notifications"
branch_labels = None
depends_on = None


def upgrade():
    # batch_alter_table so this also runs on SQLite (used in tests).
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.add_column(sa.Column("address", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("latitude", sa.Numeric(9, 6), nullable=True))
        batch_op.add_column(sa.Column("longitude", sa.Numeric(9, 6), nullable=True))
        batch_op.add_column(sa.Column("geocoded_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            "ck_appointments_latitude_range",
            "latitude IS NULL OR (latitude BETWEEN -90 AND 90)",
        )
        batch_op.create_check_constraint(
            "ck_appointments_longitude_range",
            "longitude IS NULL OR (longitude BETWEEN -180 AND 180)",
        )
        batch_op.create_check_constraint(
            "ck_appointments_lat_lng_together",
            "(latitude IS NULL) = (longitude IS NULL)",
        )


def downgrade():
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.drop_constraint("ck_appointments_lat_lng_together", type_="check")
        batch_op.drop_constraint("ck_appointments_longitude_range", type_="check")
        batch_op.drop_constraint("ck_appointments_latitude_range", type_="check")
        batch_op.drop_column("geocoded_at")
        batch_op.drop_column("longitude")
        batch_op.drop_column("latitude")
        batch_op.drop_column("address")
