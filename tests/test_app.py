import unittest
from unittest.mock import patch

from app import app


class FakeCursor:
    def __init__(self):
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params):
        self.queries.append((query, params))

    def fetchone(self):
        return [42]


class FakeConn:
    def __init__(self):
        self.cursor_obj = FakeCursor()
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
        self.assertEqual(body['lead_id'], 42)
        self.assertTrue(fake_conn.committed)


if __name__ == '__main__':
    unittest.main()
