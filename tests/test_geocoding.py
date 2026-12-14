"""Google Geocoding (address -> lat/lng), the backfill command, and the dashboard map key."""

from unittest.mock import MagicMock, patch

import requests

import geocoding
from extensions import db
from models import Appointment

from helpers import DatabaseTestCase
from test_appointments import appointment_payload

SEATTLE = {'lat': 47.6062095, 'lng': -122.3320708}


def google_response(status='OK', results=None, error_message=None):
    body = {'status': status, 'results': results if results is not None else []}
    if error_message:
        body['error_message'] = error_message
    response = MagicMock()
    response.json.return_value = body
    response.raise_for_status.return_value = None
    return response


def found(location=SEATTLE):
    return google_response(results=[{'geometry': {'location': location}}])


class GeocodeTestCase(DatabaseTestCase):
    app_overrides = {'GOOGLE_GEOCODING_API_KEY': 'test-key'}

    @patch('geocoding.requests.get', return_value=found())
    def test_returns_rounded_coordinates(self, mock_get):
        self.assertEqual(geocoding.geocode(' 123 Main St, Seattle, WA '), (47.606209, -122.332071))
        params = mock_get.call_args.kwargs['params']
        self.assertEqual(params['address'], '123 Main St, Seattle, WA')
        self.assertEqual(params['key'], 'test-key')
        self.assertEqual(params['region'], 'us')
        self.assertIn('timeout', mock_get.call_args.kwargs)

    @patch('geocoding.requests.get')
    def test_no_key_makes_no_request(self, mock_get):
        self.app.config['GOOGLE_GEOCODING_API_KEY'] = None
        self.assertIsNone(geocoding.geocode('123 Main St'))
        mock_get.assert_not_called()

    @patch('geocoding.requests.get')
    def test_blank_address_makes_no_request(self, mock_get):
        self.assertIsNone(geocoding.geocode('   '))
        mock_get.assert_not_called()

    @patch('geocoding.requests.get', return_value=google_response('ZERO_RESULTS'))
    def test_unknown_address(self, _):
        self.assertIsNone(geocoding.geocode('nowhere at all'))

    @patch('geocoding.requests.get',
           return_value=google_response('REQUEST_DENIED', error_message='API key not valid'))
    def test_setup_problem_is_logged(self, _):
        with self.assertLogs('geocoding', 'WARNING') as logs:
            self.assertIsNone(geocoding.geocode('123 Main St'))
        self.assertIn('REQUEST_DENIED', logs.output[0])

    @patch('geocoding.requests.get', side_effect=requests.ConnectionError('offline'))
    def test_network_error_is_logged(self, _):
        with self.assertLogs('geocoding', 'WARNING'):
            self.assertIsNone(geocoding.geocode('123 Main St'))

    @patch('geocoding.requests.get', return_value=found())
    def test_booking_stores_coordinates(self, _):
        body = self.client.post('/api/appointments', json=appointment_payload()).get_json()
        self.assertEqual((body['latitude'], body['longitude']), (47.606209, -122.332071))
        self.assertIsNotNone(body['geocoded_at'])

    @patch('geocoding.requests.get', side_effect=requests.Timeout('slow'))
    def test_booking_succeeds_when_geocoding_fails(self, _):
        with self.assertLogs('geocoding', 'WARNING'):
            response = self.client.post('/api/appointments', json=appointment_payload())
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.get_json()['latitude'])


class GeocodeCommandTestCase(DatabaseTestCase):
    def add(self, address):
        appointment = Appointment(
            client_name='Jaden', client_email='jaden@example.com', project_type='Interior Painting',
            requested_start=db.func.now(), address=address, status='pending',
        )
        db.session.add(appointment)
        db.session.commit()
        return appointment.id

    def test_fills_in_missing_coordinates(self):
        self.app.config['GOOGLE_GEOCODING_API_KEY'] = 'test-key'
        first = self.add('123 Main St, Seattle, WA')
        second = self.add('nowhere at all')
        no_address = self.add(None)
        responses = {'123 Main St, Seattle, WA': found(), 'nowhere at all': google_response('ZERO_RESULTS')}
        with patch('geocoding.requests.get', side_effect=lambda url, params, timeout: responses[params['address']]):
            result = self.app.test_cli_runner().invoke(args=['geocode-appointments'])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn('Geocoded 1 of 2', result.output)
        self.assertIn(f'#{second}: no match', result.output)
        self.assertIsNotNone(db.session.get(Appointment, first).latitude)
        self.assertIsNone(db.session.get(Appointment, no_address).latitude)

    def test_requires_key(self):
        result = self.app.test_cli_runner().invoke(args=['geocode-appointments'])
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('GOOGLE_GEOCODING_API_KEY', result.output)


class DashboardMapKeyTestCase(DatabaseTestCase):
    def dashboard(self):
        from test_admin import PASSWORD
        import pyotp
        from admin_auth import hash_password, new_totp_secret
        from models import AdminUser

        secret = new_totp_secret()
        db.session.add(AdminUser(username='owner', password_hash=hash_password(PASSWORD), totp_secret=secret))
        db.session.commit()
        self.client.post('/admin/login', data={
            'username': 'owner', 'password': PASSWORD, 'code': pyotp.TOTP(secret).now(),
        })
        return self.client.get('/admin').get_data(as_text=True)

    def test_embed_key_reaches_dashboard(self):
        self.app.config['GOOGLE_MAPS_EMBED_API_KEY'] = 'embed-key'
        self.assertIn('data-maps-key="embed-key"', self.dashboard())

    def test_geocoding_key_never_reaches_dashboard(self):
        self.app.config['GOOGLE_GEOCODING_API_KEY'] = 'server-secret'
        page = self.dashboard()
        self.assertNotIn('server-secret', page)
        self.assertIn('data-maps-key=""', page)
