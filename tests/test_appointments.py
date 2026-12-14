import unittest
from unittest.mock import patch

from extensions import db
from models import Appointment, Lead, Notification

from geocoding import GeocodeResult
from helpers import ADMIN_HEADERS, DatabaseTestCase

FUTURE = '2099-05-01T09:00:00-07:00'


def appointment_payload(**overrides):
    payload = {
        'client_name': 'Jaden',
        'client_email': 'jaden@example.com',
        'client_phone': '555-0101',
        'project_type': 'Exterior Painting',
        'requested_start': FUTURE,
        'address': '123 Main St, Seattle, WA',
        'notes': 'Two-story house',
    }
    payload.update(overrides)
    return payload


class CreateAppointmentTestCase(DatabaseTestCase):
    def post(self, **overrides):
        return self.client.post('/api/appointments', json=appointment_payload(**overrides))

    def test_create_success_stores_pending_appointment(self):
        response = self.post()
        self.assertEqual(response.status_code, 201)
        body = response.get_json()
        self.assertEqual(body['status'], 'pending')
        self.assertEqual(body['client_name'], 'Jaden')
        # Stored in UTC.
        self.assertEqual(body['requested_start'], '2099-05-01T16:00:00+00:00')
        self.assertEqual(Appointment.query.count(), 1)

    def test_create_queues_email_and_sms_notifications(self):
        appointment_id = self.post().get_json()['id']
        notifications = Notification.query.order_by(Notification.channel).all()
        self.assertEqual(
            [(n.channel, n.recipient, n.status) for n in notifications],
            [('email', 'jaden@example.com', 'pending'), ('sms', '555-0101', 'pending')],
        )
        for notification in notifications:
            self.assertEqual(notification.appointment_id, appointment_id)
            self.assertEqual(notification.payload['template'], 'appointment_requested')
            self.assertEqual(notification.payload['appointment_id'], appointment_id)

    def test_create_without_phone_queues_email_only(self):
        self.post(client_phone=None)
        self.assertEqual([n.channel for n in Notification.query.all()], ['email'])

    def test_create_missing_fields(self):
        response = self.client.post('/api/appointments', json={'client_name': 'Jaden'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            set(response.get_json()['missing']),
            {'client_email', 'project_type', 'requested_start'},
        )

    def test_create_rejects_invalid_fields(self):
        cases = {
            'requested_start': ['not a date', '2099-05-01T09:00:00', '2000-01-01T09:00:00Z'],
            'client_phone': [5550101],
            'address': [{'street': '123 Main'}],
            'notes': [42],
            'project_type': ['Roofing'],
            'lead_id': [True, '1', 999],
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = self.post(**{field: value})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(field, response.get_json()['invalid'])
        self.assertEqual(Appointment.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_create_links_existing_lead(self):
        lead = Lead(name='Jaden', email='jaden@example.com', project_type='Exterior Painting', message='Hi')
        db.session.add(lead)
        db.session.commit()
        response = self.post(lead_id=lead.id)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()['lead_id'], lead.id)
        self.assertEqual(len(lead.appointments), 1)

    def test_no_coordinates_without_geocoding_key(self):
        body = self.post().get_json()
        self.assertEqual(body['address'], '123 Main St, Seattle, WA')
        self.assertIsNone(body['latitude'])
        self.assertIsNone(body['longitude'])
        self.assertIsNone(body['geocoded_at'])

    @patch('geocoding.geocode', return_value=GeocodeResult(47.606209, -122.332069, '123 Main St, Seattle, WA 98101, USA', False))
    def test_geocoded_coordinates_are_stored(self, mock_geocode):
        body = self.post().get_json()
        mock_geocode.assert_called_once_with('123 Main St, Seattle, WA')
        self.assertEqual(body['latitude'], 47.606209)
        self.assertEqual(body['longitude'], -122.332069)
        self.assertIsNotNone(body['geocoded_at'])
        self.assertEqual(body['geocoded_address'], '123 Main St, Seattle, WA 98101, USA')
        self.assertIs(body['geocode_approximate'], False)

    @patch('geocoding.geocode')
    def test_geocoding_skipped_without_address(self, mock_geocode):
        self.assertEqual(self.post(address='  ').status_code, 201)
        mock_geocode.assert_not_called()


class AdminAppointmentTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        response = self.client.post('/api/appointments', json=appointment_payload())
        self.appointment_id = response.get_json()['id']

    def test_admin_endpoints_require_token(self):
        for headers in ({}, {'Authorization': 'Bearer wrong'}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.get('/api/appointments', headers=headers).status_code, 401)
                self.assertEqual(
                    self.client.get(f'/api/appointments/{self.appointment_id}', headers=headers).status_code,
                    401,
                )
                self.assertEqual(
                    self.client.patch(
                        f'/api/appointments/{self.appointment_id}',
                        json={'status': 'confirmed'},
                        headers=headers,
                    ).status_code,
                    401,
                )

    def test_admin_endpoints_disabled_without_configured_token(self):
        self.app.config['ADMIN_API_TOKEN'] = None
        response = self.client.get('/api/appointments', headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 503)

    def test_get_appointment(self):
        response = self.client.get(f'/api/appointments/{self.appointment_id}', headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['id'], self.appointment_id)

    def test_get_missing_appointment(self):
        response = self.client.get('/api/appointments/999', headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 404)

    def test_list_filters_by_status(self):
        self.client.post('/api/appointments', json=appointment_payload(requested_start='2099-04-01T09:00:00Z'))
        self.client.patch(
            f'/api/appointments/{self.appointment_id}', json={'status': 'confirmed'}, headers=ADMIN_HEADERS
        )
        all_items = self.client.get('/api/appointments', headers=ADMIN_HEADERS).get_json()
        self.assertEqual(len(all_items), 2)
        # Ordered by requested_start: the April appointment comes first.
        self.assertLess(all_items[0]['requested_start'], all_items[1]['requested_start'])

        confirmed = self.client.get('/api/appointments?status=confirmed', headers=ADMIN_HEADERS).get_json()
        self.assertEqual([a['id'] for a in confirmed], [self.appointment_id])

        bad = self.client.get('/api/appointments?status=done', headers=ADMIN_HEADERS)
        self.assertEqual(bad.status_code, 400)

    def test_confirm_queues_confirmation_notifications(self):
        response = self.client.patch(
            f'/api/appointments/{self.appointment_id}', json={'status': 'confirmed'}, headers=ADMIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 'confirmed')
        templates = sorted(n.payload['template'] for n in Notification.query.all())
        self.assertEqual(
            templates,
            ['appointment_confirmed', 'appointment_confirmed', 'appointment_requested', 'appointment_requested'],
        )

    def test_status_transitions(self):
        url = f'/api/appointments/{self.appointment_id}'
        steps = [
            ('done', 400),
            ('pending', 409),
            ('cancelled', 200),
            ('confirmed', 409),
            ('cancelled', 409),
        ]
        for status, expected in steps:
            with self.subTest(status=status):
                response = self.client.patch(url, json={'status': status}, headers=ADMIN_HEADERS)
                self.assertEqual(response.status_code, expected)
        self.assertEqual(db.session.get(Appointment, self.appointment_id).status, 'cancelled')

    def test_patch_missing_appointment(self):
        response = self.client.patch('/api/appointments/999', json={'status': 'confirmed'}, headers=ADMIN_HEADERS)
        self.assertEqual(response.status_code, 404)


if __name__ == '__main__':
    unittest.main()
