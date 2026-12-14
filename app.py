# Main application

# Website and scheduler looking great, portfolio needs real photos

# OS-level imports
import os
import threading

# Front-end imports
import click
from flask import Flask
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import URL

# Local imports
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
        # Email (SMTP). Unset SMTP_HOST = email notifications stay pending.
        SMTP_HOST=os.getenv("SMTP_HOST"),
        SMTP_PORT=int(os.getenv("SMTP_PORT", "587")),
        SMTP_USERNAME=os.getenv("SMTP_USERNAME"),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD"),
        EMAIL_FROM=os.getenv("EMAIL_FROM"),
        BUSINESS_NAME=os.getenv("BUSINESS_NAME", "The Duck Painting"),
        BUSINESS_TIMEZONE=os.getenv("BUSINESS_TIMEZONE", "America/Los_Angeles"),
        # Google Calendar (one-way). Unset either = no calendar sync.
        GOOGLE_SERVICE_ACCOUNT_FILE=os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE"),
        GOOGLE_CALENDAR_ID=os.getenv("GOOGLE_CALENDAR_ID"),
        APPOINTMENT_DURATION_MINUTES=int(os.getenv("APPOINTMENT_DURATION_MINUTES", "60")),
        # Seconds between background sends of pending notifications; 0 = off.
        NOTIFICATION_DISPATCH_INTERVAL=int(os.getenv("NOTIFICATION_DISPATCH_INTERVAL", "0")),
    )
    if config:
        app.config.update(config)

    db.init_app(app)
    migrate.init_app(app, db, directory=MIGRATIONS_DIR)
    app.register_blueprint(bp)
    _register_auto_migrate(app)
    _register_dispatch_worker(app)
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


def _register_dispatch_worker(app):
    """Start the background notification sender on the first request.

    Like auto-migrate, starting on first request (after migrations have run)
    keeps it out of `flask db ...` and other CLI commands.
    """
    lock = threading.Lock()
    state = {"started": False}

    @app.before_request
    def ensure_dispatch_worker():
        interval = app.config["NOTIFICATION_DISPATCH_INTERVAL"]
        if state["started"] or interval <= 0:
            return
        with lock:
            if not state["started"]:
                from notifications import start_dispatch_worker

                start_dispatch_worker(app, interval)
                state["started"] = True


def _register_cli(app):
    @app.cli.command("dispatch-notifications")
    @click.option("--limit", default=50, show_default=True)
    def dispatch_notifications(limit):
        """Send pending notifications for every configured channel."""
        from notifications import dispatch_pending

        click.echo(f"Sent {dispatch_pending(limit)} notification(s).")

    @app.cli.command("sync-calendar")
    @click.option("--limit", default=50, show_default=True)
    def sync_calendar(limit):
        """Create/delete Google Calendar events for appointments out of sync."""
        from calendar_sync import sync_pending_appointments

        click.echo(f"Synced {sync_pending_appointments(limit)} appointment(s).")


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000)
