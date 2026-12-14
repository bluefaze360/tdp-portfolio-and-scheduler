"""Owner dashboard: sign-in (password + authenticator code), session API access, delete."""

import re
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pyotp

from admin_auth import MAX_FAILED_LOGINS, hash_password, new_totp_secret
from calendar_sync import CalendarError
from extensions import db
from models import AdminUser, Appointment, Lead, Notification

from helpers import ADMIN_HEADERS, DatabaseTestCase
from test_appointments import appointment_payload
from test_calendar import FakeCalendar

PASSWORD = 'correct horse battery'


class AdminTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.secret = new_totp_secret()
        self.user = AdminUser(username='owner', password_hash=hash_password(PASSWORD), totp_secret=self.secret)
        db.session.add(self.user)
        db.session.commit()
        self.code_offset = 0

    def next_code(self):
        # Each code is accepted once, so successive sign-ins use the next 30s step.
        code = pyotp.TOTP(self.secret).at(time.time() + self.code_offset)
        self.code_offset += 30
        return code

    def login(self, username='owner', password=PASSWORD, code=None):
        return self.client.post('/admin/login', data={
            'username': username,
            'password': password,
            'code': self.next_code() if code is None else code,
        })

    def csrf(self):
        page = self.client.get('/admin').get_data(as_text=True)
        return re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)

    def make_appointment(self):
        return self.client.post('/api/appointments', json=appointment_payload()).get_json()['id']


class LoginTestCase(AdminTestCase):
    def test_dashboard_redirects_to_login_when_signed_out(self):
        response = self.client.get('/admin')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers['Location'].endswith('/admin/login'))

    def test_successful_login(self):
        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers['Location'].rstrip('/').endswith('/admin'))
        page = self.client.get('/admin')
        self.assertEqual(page.status_code, 200)
        self.assertIn('owner', page.get_data(as_text=True))
        self.assertIsNotNone(db.session.get(AdminUser, self.user.id).last_login_at)

    def test_username_is_case_insensitive(self):
        self.assertEqual(self.login(username='  Owner ').status_code, 302)

    def test_bad_credentials_are_rejected_with_one_message(self):
        attempts = {
            'wrong password': {'password': 'nope'},
            'wrong code': {'code': '000000'},
            'malformed code': {'code': 'abcdef'},
            'unknown user': {'username': 'someone'},
        }
        for name, overrides in attempts.items():
            with self.subTest(name):
                response = self.login(**overrides)
                self.assertEqual(response.status_code, 401)
                self.assertIn('Incorrect username, password, or code.', response.get_data(as_text=True))
        self.assertEqual(self.client.get('/admin').status_code, 302)

    def test_code_cannot_be_reused(self):
        code = self.next_code()
        self.assertEqual(self.login(code=code).status_code, 302)
        self.client.post('/admin/logout', data={'csrf_token': 'x'})  # wrong token: stays signed in
        with self.client.session_transaction() as sess:
            sess.clear()
        self.assertEqual(self.login(code=code).status_code, 401)

    def test_lockout_after_repeated_failures(self):
        for _ in range(MAX_FAILED_LOGINS):
            self.login(password='nope', code='000000')
        response = self.login()
        self.assertEqual(response.status_code, 401)
        self.assertIn('Too many failed attempts', response.get_data(as_text=True))

        user = db.session.get(AdminUser, self.user.id)
        user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
        self.assertEqual(self.login().status_code, 302)

    def test_disabled_without_secret_key(self):
        self.app.config['SECRET_KEY'] = None
        self.assertEqual(self.client.get('/admin/login').status_code, 503)
        self.assertEqual(self.client.get('/admin').status_code, 302)

    def test_logout_needs_csrf_token(self):
        self.login()
        self.client.post('/admin/logout', data={'csrf_token': 'wrong'})
        self.assertEqual(self.client.get('/admin').status_code, 200)
        self.client.post('/admin/logout', data={'csrf_token': self.csrf()})
        self.assertEqual(self.client.get('/admin').status_code, 302)

    def test_reset_signs_out_existing_sessions(self):
        self.login()
        user = db.session.get(AdminUser, self.user.id)
        user.session_version += 1
        db.session.commit()
        self.assertEqual(self.client.get('/admin').status_code, 302)

    def test_deleted_user_is_signed_out(self):
        self.login()
        db.session.delete(db.session.get(AdminUser, self.user.id))
        db.session.commit()
        self.assertEqual(self.client.get('/admin').status_code, 302)

    def test_security_headers(self):
        for path in ('/admin/login', '/admin'):
            with self.subTest(path):
                headers = self.client.get(path).headers
                self.assertEqual(headers['Cache-Control'], 'no-store')
                self.assertIn('noindex', headers['X-Robots-Tag'])
                self.assertEqual(headers['X-Frame-Options'], 'DENY')
                self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])

    def test_session_cookie_flags(self):
        cookie = self.login().headers['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Lax', cookie)


class SessionApiTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.appointment_id = self.make_appointment()

    def test_signed_in_session_can_list_without_token(self):
        self.login()
        response = self.client.get('/api/appointments')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()), 1)

    def test_changes_need_csrf_token(self):
        self.login()
        url = f'/api/appointments/{self.appointment_id}'
        self.assertEqual(self.client.patch(url, json={'status': 'confirmed'}).status_code, 403)
        self.assertEqual(
            self.client.patch(url, json={'status': 'confirmed'}, headers={'X-CSRF-Token': 'wrong'}).status_code,
            403,
        )
        response = self.client.patch(url, json={'status': 'confirmed'}, headers={'X-CSRF-Token': self.csrf()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 'confirmed')

    def test_signed_out_session_is_rejected(self):
        self.login()
        self.client.post('/admin/logout', data={'csrf_token': self.csrf()})
        self.assertEqual(self.client.get('/api/appointments').status_code, 401)


class DeleteAppointmentTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.appointment_id = self.make_appointment()
        self.url = f'/api/appointments/{self.appointment_id}'

    def test_requires_admin(self):
        self.assertEqual(self.client.delete(self.url).status_code, 401)
        self.login()
        self.assertEqual(self.client.delete(self.url).status_code, 403)  # no CSRF token
        self.assertIsNotNone(db.session.get(Appointment, self.appointment_id))

    def test_delete_removes_appointment_and_its_notifications(self):
        self.assertGreater(Notification.query.filter_by(appointment_id=self.appointment_id).count(), 0)
        response = self.client.delete(self.url, headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 204)
        db.session.expire_all()
        self.assertIsNone(db.session.get(Appointment, self.appointment_id))
        self.assertEqual(Notification.query.filter_by(appointment_id=self.appointment_id).count(), 0)
        self.assertEqual(Notification.query.count(), 0)  # nothing new queued: no email on delete

    def test_delete_from_dashboard_session(self):
        self.login()
        response = self.client.delete(self.url, headers={'X-CSRF-Token': self.csrf()})
        self.assertEqual(response.status_code, 204)

    def test_missing_appointment(self):
        self.assertEqual(self.client.delete('/api/appointments/999', headers=ADMIN_HEADERS).status_code, 404)

    def test_delete_removes_calendar_event(self):
        calendar = FakeCalendar()
        with patch('calendar_sync.get_calendar_client', return_value=calendar):
            self.client.patch(self.url, json={'status': 'confirmed'}, headers=ADMIN_HEADERS)
            self.assertEqual(len(calendar.events), 1)
            self.assertEqual(self.client.delete(self.url, headers=ADMIN_HEADERS).status_code, 204)
        self.assertEqual(calendar.events, {})

    def test_calendar_failure_keeps_appointment(self):
        calendar = FakeCalendar()
        with patch('calendar_sync.get_calendar_client', return_value=calendar):
            self.client.patch(self.url, json={'status': 'confirmed'}, headers=ADMIN_HEADERS)
            calendar.fail = True
            with self.assertLogs('routes', level='ERROR'):
                response = self.client.delete(self.url, headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 502)
        self.assertIsNotNone(db.session.get(Appointment, self.appointment_id))


class LeadsApiTestCase(AdminTestCase):
    def add_lead(self, name, created_at):
        lead = Lead(name=name, email=f'{name.lower()}@example.com', project_type='Interior Painting',
                    message='Paint please', created_at=created_at)
        db.session.add(lead)
        db.session.commit()
        return lead.id

    def test_requires_admin(self):
        self.assertEqual(self.client.get('/api/leads').status_code, 401)

    def test_lists_newest_first(self):
        now = datetime.now(timezone.utc)
        self.add_lead('Older', now - timedelta(days=1))
        self.add_lead('Newer', now)
        self.login()
        response = self.client.get('/api/leads')
        self.assertEqual(response.status_code, 200)
        leads = response.get_json()
        self.assertEqual([lead['name'] for lead in leads], ['Newer', 'Older'])
        self.assertEqual(leads[0]['email'], 'newer@example.com')
        self.assertTrue(leads[0]['created_at'].endswith('+00:00'))

    def test_token_access(self):
        self.add_lead('Alex', datetime.now(timezone.utc))
        response = self.client.get('/api/leads', headers=ADMIN_HEADERS)
        self.assertEqual(len(response.get_json()), 1)

    def test_dashboard_has_leads_tab(self):
        self.login()
        self.assertIn('data-filter="leads"', self.client.get('/admin').get_data(as_text=True))


class AdminCliTestCase(DatabaseTestCase):
    app_overrides = {'AUTO_MIGRATE': False}

    def run_cli(self, args, input_text):
        return self.app.test_cli_runner().invoke(args=args, input=input_text)

    def test_create_list_reset_delete(self):
        secret = new_totp_secret()
        code = pyotp.TOTP(secret).now()
        with patch('admin_cli.new_totp_secret', return_value=secret):
            result = self.run_cli(['create-admin', 'Owner'], f'{PASSWORD}\n{PASSWORD}\n{code}\n')
        self.assertEqual(result.exit_code, 0, result.output)
        user = AdminUser.query.filter_by(username='owner').one()
        self.assertEqual(user.totp_secret, secret)
        self.assertNotIn(PASSWORD, user.password_hash)

        self.assertIn('owner', self.run_cli(['list-admins'], '').output)

        duplicate = self.run_cli(['create-admin', 'owner'], '')
        self.assertNotEqual(duplicate.exit_code, 0)

        new_secret = new_totp_secret()
        with patch('admin_cli.new_totp_secret', return_value=new_secret):
            result = self.run_cli(
                ['reset-admin', 'owner'], f'{PASSWORD}x\n{PASSWORD}x\n{pyotp.TOTP(new_secret).now()}\n'
            )
        self.assertEqual(result.exit_code, 0, result.output)
        db.session.expire_all()
        self.assertEqual(user.session_version, 2)
        self.assertEqual(user.totp_secret, new_secret)

        result = self.run_cli(['delete-admin', 'owner'], 'y\n')
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(AdminUser.query.count(), 0)

    def test_short_password_and_wrong_codes_save_nothing(self):
        secret = new_totp_secret()
        with patch('admin_cli.new_totp_secret', return_value=secret):
            result = self.run_cli(
                ['create-admin', 'owner'], f'short\nshort\n{PASSWORD}\n{PASSWORD}\n000000\n000000\n000000\n'
            )
        self.assertIn('at least 12 characters', result.output)
        self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(AdminUser.query.count(), 0)
