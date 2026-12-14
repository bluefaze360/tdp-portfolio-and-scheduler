"""Add admin_users table for owner-dashboard logins (password + TOTP).

Revision ID: 0006_admin_users
Revises: 0005_appointment_calendar_event
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_admin_users"
down_revision = "0005_appointment_calendar_event"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("totp_secret", sa.Text(), nullable=False),
        sa.Column("last_totp_step", sa.BigInteger(), nullable=True),
        sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("session_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("username", name="uq_admin_users_username"),
    )


def downgrade():
    op.drop_table("admin_users")
