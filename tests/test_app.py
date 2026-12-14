import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app import create_app, database_url_from_env
from catalog import SERVICES
from extensions import db
from models import Appointment, Lead

from helpers import DatabaseTestCase


class AppTestCase(DatabaseTestCase):
    def test_homepage_renders(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'The Duck Painting', response.data)

    def test_services_endpoint(self):
        response = self.client.get('/api/services')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Interior Painting', response.get_json())

    def test_contact_validation(self):
        response = self.client.post('/api/contact', json={"name": "A"})
        self.assertEqual(response.status_code, 400)
        self.assertIn('missing', response.get_json())

    def test_contact_success(self):
        response = self.client.post(
            '/api/contact',
            json={
                'name': 'Alex',
                'email': 'alex@example.com',
                'phone': '555-0100',
                'project_type': 'Interior Painting',
                'message': 'Need two bedrooms painted',
            },
        )

        self.assertEqual(response.status_code, 201)
        body = response.get_json()
        self.assertEqual(body['message'], 'Thanks! We will contact you soon.')
        leads = Lead.query.all()
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0].name, 'Alex')
        self.assertEqual(leads[0].email, 'alex@example.com')

    def test_contact_rejects_whitespace_fields(self):
        response = self.client.post(
            '/api/contact',
            json={
                'name': '   ',
                'email': '   ',
                'project_type': 'Interior Painting',
                'message': 'Paint hallway',
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('name', response.get_json()['missing'])
        self.assertIn('email', response.get_json()['missing'])

    def _contact(self, **overrides):
        payload = {
            'name': 'Alex',
            'email': 'alex@example.com',
            'project_type': 'Interior Painting',
            'message': 'Paint hallway',
        }
        payload.update(overrides)
        return self.client.post('/api/contact', json=payload)

    def test_contact_rejects_non_string_phone(self):
        for phone in (5550100, {'number': '555'}, ['555'], True):
            with self.subTest(phone=phone):
                response = self._contact(phone=phone)
                self.assertEqual(response.status_code, 400)
                self.assertIn('phone', response.get_json()['invalid'])
        self.assertEqual(Lead.query.count(), 0)

    def test_contact_accepts_null_or_blank_phone(self):
        for phone in (None, '', '   '):
            with self.subTest(phone=phone):
                self.assertEqual(self._contact(phone=phone).status_code, 201)
        self.assertEqual([lead.phone for lead in Lead.query.all()], [None, None, None])

    def test_contact_rejects_unknown_project_type(self):
        response = self._contact(project_type='Roofing')
        self.assertEqual(response.status_code, 400)
        self.assertIn('project_type', response.get_json()['invalid'])

    def test_services_endpoint_and_form_share_one_list(self):
        self.assertEqual(self.client.get('/api/services').get_json(), SERVICES)
        page = self.client.get('/').get_data(as_text=True)
        for service in SERVICES:
            self.assertIn(f'<option>{service}</option>', page)

    def test_portfolio_page_and_endpoint(self):
        self.assertEqual(self.client.get('/portfolio').status_code, 200)
        response = self.client.get('/api/portfolio')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json())
        for project in response.get_json():
            self.assertIn('before_image', project)
            self.assertIn('after_image', project)

    def test_schedule_form_asks_for_job_site_address(self):
        page = self.client.get('/schedule').get_data(as_text=True)
        self.assertIn('name="address"', page)

    def test_schedule_page_uses_catalog_services(self):
        response = self.client.get('/schedule')
        self.assertEqual(response.status_code, 200)
        for service in SERVICES:
            self.assertIn(f'<option>{service}</option>', response.get_data(as_text=True))

    def test_schedule_availability_requires_valid_date_and_timezone(self):
        self.assertEqual(self.client.get('/api/schedule').status_code, 400)
        self.assertEqual(self.client.get('/api/schedule?date=not-a-date').status_code, 400)
        self.assertEqual(
            self.client.get('/api/schedule?date=2099-05-01&utc_offset=900').status_code,
            400,
        )

    def test_schedule_availability_returns_booked_local_times(self):
        db.session.add_all(
            [
                Appointment(
                    client_name='Alex',
                    client_email='alex@example.com',
                    project_type='Interior Painting',
                    requested_start=datetime(2099, 5, 1, 16, tzinfo=timezone.utc),
                    status='pending',
                ),
                Appointment(
                    client_name='Jordan',
                    client_email='jordan@example.com',
                    project_type='Interior Painting',
                    requested_start=datetime(2099, 5, 1, 17, tzinfo=timezone.utc),
                    status='cancelled',
                ),
            ]
        )
        db.session.commit()

        response = self.client.get('/api/schedule?date=2099-05-01&utc_offset=420')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['booked_times'], ['09:00'])


class AutoMigrateTestCase(unittest.TestCase):
    def _app(self, auto_migrate):
        return create_app({
            'TESTING': True,
            'SQLALCHEMY_DATABASE_URI': 'sqlite://',
            'AUTO_MIGRATE': auto_migrate,
        })

    @patch('schema.upgrade_database')
    def test_migrations_run_once_before_first_request(self, mock_upgrade):
        client = self._app(auto_migrate=True).test_client()
        client.get('/api/services')
        client.get('/api/services')
        mock_upgrade.assert_called_once()

    @patch('schema.upgrade_database')
    def test_migrations_skipped_when_disabled(self, mock_upgrade):
        self._app(auto_migrate=False).test_client().get('/api/services')
        mock_upgrade.assert_not_called()

    @patch('schema.upgrade_database', side_effect=RuntimeError('db down'))
    def test_failed_migration_is_retried_on_next_request(self, mock_upgrade):
        app = self._app(auto_migrate=True)
        app.testing = False  # let errors become 500s instead of raising
        client = app.test_client()
        with self.assertLogs(app.logger, 'ERROR'):
            self.assertEqual(client.get('/api/services').status_code, 500)
            self.assertEqual(client.get('/api/services').status_code, 500)
        self.assertEqual(mock_upgrade.call_count, 2)


class DatabaseUrlTestCase(unittest.TestCase):
    def test_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                database_url_from_env(),
                'postgresql+psycopg://postgres@localhost:5432/painting_contractor',
            )

    def test_libpq_keyword_string_from_old_readme(self):
        dsn = 'dbname=painting_contractor user=postgres host=localhost port=5432'
        with patch.dict(os.environ, {'DATABASE_URL': dsn}):
            self.assertEqual(
                database_url_from_env(),
                'postgresql+psycopg://postgres@localhost:5432/painting_contractor',
            )

    def test_postgres_scheme_uses_psycopg_driver(self):
        with patch.dict(os.environ, {'DATABASE_URL': 'postgres://u:p@db:5432/x'}):
            self.assertEqual(database_url_from_env(), 'postgresql+psycopg://u:p@db:5432/x')


if __name__ == '__main__':
    unittest.main()
