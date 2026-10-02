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
        "ADMIN_API_TOKEN": ADMIN_TOKEN,
    }
    config.update(overrides)
    return create_app(config)


class DatabaseTestCase(unittest.TestCase):
    """Fresh app + empty in-memory database per test."""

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
