import os
import threading

import click
from flask import Flask
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import URL

from extensions import db, migrate
from routes import bp

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/painting_contractor"


def database_url_from_env():
    """Read DATABASE_URL and turn it into a SQLAlchemy URL.

    Accepts a postgres:// / postgresql:// URL, or the libpq keyword form the
    app used before (e.g. "dbname=painting_contractor user=postgres host=localhost").
    """
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        return DEFAULT_DATABASE_URL
    if "://" not in raw:
        params = conninfo_to_dict(raw)
        return URL.create(
            "postgresql+psycopg",
            username=params.get("user"),
            password=params.get("password"),
            host=params.get("host"),
            port=int(params["port"]) if params.get("port") else None,
            database=params.get("dbname"),
        ).render_as_string(hide_password=False)
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw[len(prefix):]
    return raw


def create_app(config=None):
    """Application factory. `flask run`, gunicorn ("app:create_app()") and
    `python app.py` all go through here."""
    app = Flask(__name__)
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=database_url_from_env(),
        AUTO_MIGRATE=os.getenv("AUTO_MIGRATE", "1") == "1",
        ADMIN_API_TOKEN=os.getenv("ADMIN_API_TOKEN"),
    )
    if config:
        app.config.update(config)

    db.init_app(app)
    migrate.init_app(app, db, directory=MIGRATIONS_DIR)
    app.register_blueprint(bp)
    _register_auto_migrate(app)
    _register_cli(app)
    return app


def _register_auto_migrate(app):
    """Run pending migrations before the first request this process serves.

    Doing it on first request (rather than at import or in create_app) means
    it happens however the server is started, but never during `flask db ...`
    commands, which manage the schema themselves.
    """
    lock = threading.Lock()
    state = {"done": False}

    @app.before_request
    def ensure_schema():
        if state["done"] or not app.config["AUTO_MIGRATE"]:
            return
        with lock:
            if not state["done"]:
                from schema import upgrade_database

                upgrade_database()
                state["done"] = True


def _register_cli(app):
    @app.cli.command("dispatch-notifications")
    @click.option("--limit", default=50, show_default=True)
    def dispatch_notifications(limit):
        """Send pending notifications (no-op until a provider is wired up)."""
        from notifications import dispatch_pending

        click.echo(f"Sent {dispatch_pending(limit)} notification(s).")


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000)
