"""Runs the real Alembic migrations against a throwaway SQLite file."""

import os
import tempfile
import unittest

import flask_migrate
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from extensions import db
from schema import upgrade_database

from helpers import make_app

HEAD = '0008_appointment_geocode_quality'


class MigrationTestCase(unittest.TestCase):
    def setUp(self):
        handle, self.db_path = tempfile.mkstemp(suffix='.sqlite')
        os.close(handle)
        self.app = make_app(SQLALCHEMY_DATABASE_URI=f'sqlite:///{self.db_path}')
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()
        os.remove(self.db_path)

    def current_revision(self):
        with db.engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()

    def tables(self):
        return set(inspect(db.engine).get_table_names())

    def test_upgrade_and_downgrade(self):
        flask_migrate.upgrade()
        self.assertEqual(self.current_revision(), HEAD)
        self.assertTrue({'leads', 'appointments', 'notifications', 'admin_users'} <= self.tables())
        columns = {c['name'] for c in inspect(db.engine).get_columns('appointments')}
        self.assertTrue({'address', 'latitude', 'longitude', 'geocoded_at'} <= columns)

        self.assertIn('google_event_id', columns)

        self.assertTrue({'geocoded_address', 'geocode_approximate'} <= columns)
        flask_migrate.downgrade(revision='0007_leads_created_at_tz')
        columns = {c['name'] for c in inspect(db.engine).get_columns('appointments')}
        self.assertNotIn('geocode_approximate', columns)

        self.assertIn('admin_users', self.tables())
        flask_migrate.downgrade(revision='0005_appointment_calendar_event')
        self.assertNotIn('admin_users', self.tables())

        flask_migrate.downgrade(revision='0004_appointment_location')
        columns = {c['name'] for c in inspect(db.engine).get_columns('appointments')}
        self.assertNotIn('google_event_id', columns)

        flask_migrate.downgrade(revision='0003_notifications')
        columns = {c['name'] for c in inspect(db.engine).get_columns('appointments')}
        self.assertNotIn('latitude', columns)

        flask_migrate.downgrade(revision='base')
        self.assertEqual(self.tables() - {'alembic_version'}, set())

    def test_migrations_match_models(self):
        flask_migrate.upgrade()
        with db.engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
        self.assertEqual(diff, [])

    def test_existing_pre_migration_database_is_adopted(self):
        # The table exactly as the old init_db() created it, with data in it.
        with db.engine.begin() as conn:
            conn.execute(text(
                'CREATE TABLE leads (id INTEGER PRIMARY KEY, name TEXT NOT NULL, '
                'email TEXT NOT NULL, phone TEXT, project_type TEXT NOT NULL, '
                'message TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)'
            ))
            conn.execute(text(
                "INSERT INTO leads (name, email, project_type, message) "
                "VALUES ('Alex', 'alex@example.com', 'Interior Painting', 'hi')"
            ))

        upgrade_database()

        self.assertEqual(self.current_revision(), HEAD)
        self.assertIn('appointments', self.tables())
        with db.engine.connect() as conn:
            self.assertEqual(conn.execute(text('SELECT name FROM leads')).scalar_one(), 'Alex')

    def test_upgrade_database_is_idempotent(self):
        upgrade_database()
        upgrade_database()
        self.assertEqual(self.current_revision(), HEAD)


if __name__ == '__main__':
    unittest.main()
