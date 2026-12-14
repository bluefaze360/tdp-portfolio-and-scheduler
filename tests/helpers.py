import unittest

from app import create_app
from extensions import db

ADMIN_TOKEN = "test-admin-token"
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def make_app(**overrides):
    config = {
        "TESTING": True,
        # In-memory SQLite stands in for Postgres: no server needed and each
        # test starts from an empty schema.
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "AUTO_MIGRATE": False,
        # No background sender thread in tests; DispatchWorkerTestCase turns it on.
        "NOTIFICATION_DISPATCH_INTERVAL": 0,
        # Never call Google from tests; geocoding tests mock the HTTP call.
        "GOOGLE_GEOCODING_API_KEY": None,
        "GOOGLE_MAPS_EMBED_API_KEY": None,
        "ADMIN_API_TOKEN": ADMIN_TOKEN,
        "SECRET_KEY": "test-secret-key",
        # The test client talks plain http.
        "SESSION_COOKIE_SECURE": False,
    }
    config.update(overrides)
    return create_app(config)


class DatabaseTestCase(unittest.TestCase):
    """Fresh app + empty in-memory DB per test."""

    app_overrides = {}

    def setUp(self):
        self.app = make_app(**self.app_overrides)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()
