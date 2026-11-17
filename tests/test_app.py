import unittest
from unittest.mock import patch

from app import app


_UNSET = object()


class FakeCursor:
    def __init__(self, fetchone_result=_UNSET, fetchall_result=None):
        self.queries = []
        self.fetchone_result = [42] if fetchone_result is _UNSET else fetchone_result
        self.fetchall_result = fetchall_result if fetchall_result is not None else []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params):
        self.queries.append((query, params))

    def fetchone(self):
        return self.fetchone_result

    def fetchall(self):
        return self.fetchall_result


class FakeConn:
    def __init__(self, fetchone_result=_UNSET, fetchall_result=None):
        self.cursor_obj = FakeCursor(fetchone_result, fetchall_result)
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.committed = True


class AppTestCase(unittest.TestCase):
    def setUp(self):
        app.testing = True
        self.client = app.test_client()

    def test_homepage_renders(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Brush & Beam Painting', response.data)

    def test_services_endpoint(self):
        response = self.client.get('/api/services')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Interior Painting', response.get_json())

    def test_contact_validation(self):
        response = self.client.post('/api/contact', json={"name": "A"})
        self.assertEqual(response.status_code, 400)
        self.assertIn('missing', response.get_json())

    @patch('app.get_db_connection')
    def test_contact_success(self, mock_get_conn):
        fake_conn = FakeConn()
        mock_get_conn.return_value = fake_conn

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
        self.assertTrue(fake_conn.committed)
        self.assertEqual(len(fake_conn.cursor_obj.queries), 1)
        _, params = fake_conn.cursor_obj.queries[0]
        self.assertEqual(params[0], 'Alex')
        self.assertEqual(params[1], 'alex@example.com')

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

    def test_portfolio_page_renders(self):
        response = self.client.get('/portfolio')
        self.assertEqual(response.status_code, 200)

    def test_schedule_page_renders(self):
        response = self.client.get('/schedule')
        self.assertEqual(response.status_code, 200)

    def test_portfolio_endpoint(self):
        response = self.client.get('/api/portfolio')
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(len(body) > 0)
        self.assertIn('title', body[0])
        self.assertIn('image', body[0])

    def test_schedule_availability_requires_date(self):
        response = self.client.get('/api/schedule')
        self.assertEqual(response.status_code, 400)

    @patch('app.get_db_connection')
    def test_schedule_availability_returns_booked_times(self, mock_get_conn):
        fake_conn = FakeConn(fetchall_result=[('09:00',), ('13:00',)])
        mock_get_conn.return_value = fake_conn

        response = self.client.get('/api/schedule?date=2026-08-01')
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body['date'], '2026-08-01')
        self.assertEqual(body['booked_times'], ['09:00', '13:00'])

    def test_schedule_post_validation(self):
        response = self.client.post('/api/schedule', json={'name': 'Alex'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('missing', response.get_json())

    @patch('app.get_db_connection')
    def test_schedule_post_success(self, mock_get_conn):
        fake_conn = FakeConn(fetchone_result=None)
        mock_get_conn.return_value = fake_conn

        response = self.client.post(
            '/api/schedule',
            json={
                'name': 'Alex',
                'email': 'alex@example.com',
                'phone': '555-0100',
                'project_type': 'Interior Painting',
                'date': '2026-08-01',
                'time': '09:00',
                'notes': 'Two bedrooms',
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(fake_conn.committed)
        insert_query, params = fake_conn.cursor_obj.queries[-1]
        self.assertIn('INSERT INTO appointments', insert_query)
        self.assertEqual(params[0], 'Alex')
        self.assertEqual(params[4], '2026-08-01')
        self.assertEqual(params[5], '09:00')

    @patch('app.get_db_connection')
    def test_schedule_post_conflict(self, mock_get_conn):
        fake_conn = FakeConn(fetchone_result=[1])
        mock_get_conn.return_value = fake_conn

        response = self.client.post(
            '/api/schedule',
            json={
                'name': 'Alex',
                'email': 'alex@example.com',
                'project_type': 'Interior Painting',
                'date': '2026-08-01',
                'time': '09:00',
            },
        )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(fake_conn.committed)


if __name__ == '__main__':
    unittest.main()
