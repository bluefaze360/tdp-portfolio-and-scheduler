import re
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import calendar_sync
import notifications
from calendar_sync import CalendarError, GoogleCalendarClient, event_body, event_id_for
from extensions import db
from models import Appointment

from helpers import ADMIN_HEADERS, DatabaseTestCase


class FakeCalendar:
    def __init__(self, fail=False):
        self.fail = fail
        self.events = {}

    def create_event(self, event_id, body):
        if self.fail:
            raise CalendarError('calendar down')
        self.events[event_id] = body
        return event_id

    def delete_event(self, event_id):
        if self.fail:
            raise CalendarError('calendar down')
        self.events.pop(event_id, None)


def response(status, json=None, text=''):
    r = MagicMock(status_code=status, text=text)
    r.json.return_value = json or {}
    return r


class GoogleCalendarClientTestCase(unittest.TestCase):
    def client(self, **responses):
        session = MagicMock()
        session.post.return_value = responses.get('post')
        session.delete.return_value = responses.get('delete')
        return GoogleCalendarClient('owner@gmail.com', session), session

    def test_not_configured_without_both_settings(self):
        self.assertIsNone(GoogleCalendarClient.from_config({}))
        self.assertIsNone(GoogleCalendarClient.from_config({'GOOGLE_CALENDAR_ID': 'x'}))
        self.assertIsNone(GoogleCalendarClient.from_config({'GOOGLE_SERVICE_ACCOUNT_FILE': 'k.json'}))

    def test_create_posts_event_with_our_id(self):
        client, session = self.client(post=response(200, {'id': 'tdp1a2'}))
        self.assertEqual(client.create_event('tdp1a2', {'summary': 'x'}), 'tdp1a2')
        url = session.post.call_args.args[0]
        self.assertEqual(
            url, 'https://www.googleapis.com/calendar/v3/calendars/owner%40gmail.com/events'
        )
        self.assertEqual(session.post.call_args.kwargs['json'], {'summary': 'x', 'id': 'tdp1a2'})

    def test_create_existing_event_is_success(self):
        client, _ = self.client(post=response(409))
        self.assertEqual(client.create_event('tdp1a2', {}), 'tdp1a2')

    def test_create_error_raises(self):
        client, _ = self.client(post=response(403, text='forbidden'))
        with self.assertRaisesRegex(CalendarError, '403'):
            client.create_event('tdp1a2', {})

    def test_delete_already_gone_is_success(self):
        for status in (204, 404, 410):
            with self.subTest(status=status):
                client, session = self.client(delete=response(status))
                client.delete_event('tdp1a2')
                self.assertTrue(session.delete.call_args.args[0].endswith('/events/tdp1a2'))

    def test_delete_error_raises(self):
        client, _ = self.client(delete=response(500))
        with self.assertRaises(CalendarError):
            client.delete_event('tdp1a2')


class EventContentTestCase(DatabaseTestCase):
    def appointment(self, **overrides):
        fields = dict(
            client_name='Jaden',
            client_email='jaden@example.com',
            client_phone='555-0101',
            project_type='Exterior Painting',
            requested_start=datetime(2099, 5, 1, 16, tzinfo=timezone.utc),
            notes='Two-story house',
            address='123 Main St, Seattle, WA',
        )
        fields.update(overrides)
        appointment = Appointment(**fields)
        db.session.add(appointment)
        db.session.commit()
        return appointment

    def test_event_id_uses_only_allowed_characters(self):
        event_id = event_id_for(self.appointment())
        self.assertRegex(event_id, r'^[a-v0-9]{5,1024}$')

    def test_event_body(self):
        body = event_body(self.appointment(), 60, 'America/Los_Angeles')
        self.assertEqual(body['summary'], 'Consultation: Jaden (Exterior Painting)')
        self.assertEqual(body['location'], '123 Main St, Seattle, WA')
        self.assertEqual(body['start']['dateTime'], '2099-05-01T16:00:00+00:00')
        self.assertEqual(body['end']['dateTime'], '2099-05-01T17:00:00+00:00')
        self.assertEqual(body['start']['timeZone'], 'America/Los_Angeles')
        for text in ('jaden@example.com', '555-0101', 'Two-story house'):
            self.assertIn(text, body['description'])

    def test_event_body_without_optional_fields(self):
        body = event_body(self.appointment(client_phone=None, notes=None, address=None), 30, 'UTC')
        self.assertNotIn('location', body)
        self.assertNotIn('Phone', body['description'])
        self.assertEqual(body['end']['dateTime'], '2099-05-01T16:30:00+00:00')


class CalendarSyncTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.calendar = FakeCalendar()
        patcher = patch('calendar_sync.get_calendar_client', side_effect=lambda: self.calendar)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.appointment_id = self.client.post('/api/appointments', json={
            'client_name': 'Jaden',
            'client_email': 'jaden@example.com',
            'project_type': 'Exterior Painting',
            'requested_start': '2099-05-01T09:00:00-07:00',
        }).get_json()['id']

    def set_status(self, status):
        return self.client.patch(
            f'/api/appointments/{self.appointment_id}', json={'status': status}, headers=ADMIN_HEADERS
        )

    def stored(self):
        return db.session.get(Appointment, self.appointment_id)

    def test_pending_appointment_has_no_event(self):
        self.assertEqual(self.calendar.events, {})
        self.assertIsNone(self.stored().google_event_id)

    def test_confirm_creates_event(self):
        body = self.set_status('confirmed').get_json()
        self.assertEqual(list(self.calendar.events), [body['google_event_id']])
        self.assertIsNotNone(body['google_event_id'])

    def test_cancel_deletes_event(self):
        self.set_status('confirmed')
        self.set_status('cancelled')
        self.assertEqual(self.calendar.events, {})
        self.assertIsNone(self.stored().google_event_id)

    def test_cancel_pending_appointment_touches_nothing(self):
        self.assertEqual(self.set_status('cancelled').status_code, 200)
        self.assertEqual(self.calendar.events, {})

    def test_calendar_failure_does_not_block_status_change_and_is_retried(self):
        self.calendar.fail = True
        with self.assertLogs('calendar_sync', 'ERROR'):
            response = self.set_status('confirmed')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stored().status, 'confirmed')
        self.assertIsNone(self.stored().google_event_id)

        self.calendar.fail = False
        self.assertEqual(calendar_sync.sync_pending_appointments(), 1)
        self.assertIsNotNone(self.stored().google_event_id)
        self.assertEqual(calendar_sync.sync_pending_appointments(), 0)  # nothing left

    def test_failed_delete_is_retried(self):
        self.set_status('confirmed')
        self.calendar.fail = True
        with self.assertLogs('calendar_sync', 'ERROR'):
            self.set_status('cancelled')
        self.assertIsNotNone(self.stored().google_event_id)

        self.calendar.fail = False
        self.assertEqual(calendar_sync.sync_pending_appointments(), 1)
        self.assertEqual(self.calendar.events, {})

    def test_background_pass_runs_calendar_sync(self):
        self.calendar.fail = True
        with self.assertLogs('calendar_sync', 'ERROR'):
            self.set_status('confirmed')
        self.calendar.fail = False
        notifications.run_dispatch_once(self.app)
        self.assertEqual(len(self.calendar.events), 1)

    def test_cli_command(self):
        result = self.app.test_cli_runner().invoke(args=['sync-calendar'])
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Synced 0 appointment(s).', result.output)


class NotConfiguredTestCase(DatabaseTestCase):
    def test_confirm_works_without_calendar_settings(self):
        appointment_id = self.client.post('/api/appointments', json={
            'client_name': 'Jaden',
            'client_email': 'jaden@example.com',
            'project_type': 'Exterior Painting',
            'requested_start': '2099-05-01T09:00:00-07:00',
        }).get_json()['id']
        response = self.client.patch(
            f'/api/appointments/{appointment_id}', json={'status': 'confirmed'}, headers=ADMIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()['google_event_id'])
        self.assertEqual(calendar_sync.sync_pending_appointments(), 0)


if __name__ == '__main__':
    unittest.main()
