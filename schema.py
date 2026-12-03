"""Bring the database schema up to date with the migrations in migrations/."""

import logging

import flask_migrate
from sqlalchemy import inspect, text

# Local imports
from extensions import db

# Revision matching the `leads` table the old init_db() created.
BASELINE_REVISION = "0001_baseline_leads"
# Arbitrary constant key for pg_advisory_lock so concurrent workers
# don't run migrations at the same time.
MIGRATION_LOCK_KEY = 4970011

log = logging.getLogger(__name__)


def upgrade_database():
    """Run pending migrations. Must be called inside an app context.

    Databases created by the old init_db() already have `leads` but no
    alembic_version table; those are stamped at the baseline first so the
    baseline migration doesn't try to recreate `leads`.
    """
    engine = db.engine
    is_postgres = engine.dialect.name == "postgresql"
    with engine.connect() as conn:
        if is_postgres:
            conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK_KEY})
        try:
            inspector = inspect(conn)
            if inspector.has_table("leads") and not inspector.has_table("alembic_version"):
                log.info("Pre-migration database found; stamping %s", BASELINE_REVISION)
                flask_migrate.stamp(revision=BASELINE_REVISION)
            flask_migrate.upgrade()
        finally:
            if is_postgres:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK_KEY})
