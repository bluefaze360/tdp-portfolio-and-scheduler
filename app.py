# Main application

# Website and scheduler looking great, portfolio needs real photos

# OS-level imports
import os
import threading
from datetime import timedelta

# Front-end imports
import click
from flask import Flask
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import URL

# Local imports
from extensions import db, migrate
from admin_cli import register_admin_cli
from admin_routes import admin_bp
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
        # Owner dashboard sign-in (admin_auth.py). Unset SECRET_KEY = dashboard disabled.
        SECRET_KEY=os.getenv("SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Set SESSION_COOKIE_SECURE=0 only for local development over plain http.
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "1") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        # Email (SMTP). Unset SMTP_HOST = email notifications stay pending.
        SMTP_HOST=os.getenv("SMTP_HOST"),
        SMTP_PORT=int(os.getenv("SMTP_PORT", "587")),
        SMTP_USERNAME=os.getenv("SMTP_USERNAME"),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD"),
        EMAIL_FROM=os.getenv("EMAIL_FROM"),
        # Where new contact-form leads are emailed. Unset = no lead alerts.
        OWNER_EMAIL=os.getenv("OWNER_EMAIL"),
        BUSINESS_NAME=os.getenv("BUSINESS_NAME", "The Duck Painting"),
        BUSINESS_TIMEZONE=os.getenv("BUSINESS_TIMEZONE", "America/Los_Angeles"),
        # Google Calendar (one-way). Unset either = no calendar sync.
        GOOGLE_SERVICE_ACCOUNT_FILE=os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE"),
        GOOGLE_CALENDAR_ID=os.getenv("GOOGLE_CALENDAR_ID"),
        APPOINTMENT_DURATION_MINUTES=int(os.getenv("APPOINTMENT_DURATION_MINUTES", "60")),
        # Google Maps. The geocoding key stays on the server (address -> pin on
        # booking); the embed key is sent to the dashboard for its map frames,
        # so restrict it to your site's address. Unset = no pins / no maps.
        GOOGLE_GEOCODING_API_KEY=os.getenv("GOOGLE_GEOCODING_API_KEY"),
        GOOGLE_MAPS_EMBED_API_KEY=os.getenv("GOOGLE_MAPS_EMBED_API_KEY"),
        GEOCODING_REGION=os.getenv("GEOCODING_REGION", "us"),
        # Seconds between background passes that send pending notifications and
        # retry calendar syncs. On by default (30s); 0 = off.
        NOTIFICATION_DISPATCH_INTERVAL=int(os.getenv("NOTIFICATION_DISPATCH_INTERVAL", "30")),
    )
    if config:
        app.config.update(config)

    db.init_app(app)
    migrate.init_app(app, db, directory=MIGRATIONS_DIR)
    app.register_blueprint(bp)
    app.register_blueprint(admin_bp)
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
    register_admin_cli(app)

    @app.cli.command("dispatch-notifications")
    @click.option("--limit", default=50, show_default=True)
    def dispatch_notifications(limit):
        """Send pending notifications for every configured channel."""
        from notifications import dispatch_pending

        click.echo(f"Sent {dispatch_pending(limit)} notification(s).")

    @app.cli.command("geocode-appointments")
    @click.option("--limit", default=100, show_default=True)
    @click.option("--all", "redo_all", is_flag=True,
                  help="Re-check every appointment with an address, not just ones without a pin.")
    def geocode_appointments(limit, redo_all):
        """Look up map pins for appointments that have an address but no coordinates."""
        import geocoding
        from models import Appointment

        if not app.config.get("GOOGLE_GEOCODING_API_KEY"):
            raise click.ClickException("GOOGLE_GEOCODING_API_KEY is not set.")
        query = Appointment.query.filter(Appointment.address.isnot(None))
        if not redo_all:
            query = query.filter(Appointment.latitude.is_(None))
        candidates = query.order_by(Appointment.id).limit(limit).all()
        found = 0
        for appointment in candidates:
            result = geocoding.geocode(appointment.address)
            if result is None:
                # Keep any earlier pin rather than erasing it.
                click.echo(f"#{appointment.id}: no match for {appointment.address!r}")
                continue
            geocoding.apply_geocode(appointment, result)
            db.session.commit()
            found += 1
            if result.approximate:
                click.echo(f"#{appointment.id}: approximate -> {result.formatted_address}")
        click.echo(f"Geocoded {found} of {len(candidates)} appointment(s).")

    @app.cli.command("sync-calendar")
    @click.option("--limit", default=50, show_default=True)
    def sync_calendar(limit):
        """Create/delete Google Calendar events for appointments out of sync."""
        from calendar_sync import sync_pending_appointments

        click.echo(f"Synced {sync_pending_appointments(limit)} appointment(s).")


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000)
