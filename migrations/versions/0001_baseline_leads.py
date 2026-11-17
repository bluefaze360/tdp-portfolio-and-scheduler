"""Baseline: leads table as created by the original init_db().

Databases that already have `leads` from before migrations existed are
stamped at this revision instead of running it (see schema.upgrade_database).

Revision ID: 0001_baseline_leads
Revises:
Create Date: 2026-10-02
"""
from alembic import op
import sqlalchemy as sa


revision = "0001_baseline_leads"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "leads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("project_type", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )


def downgrade():
    op.drop_table("leads")
