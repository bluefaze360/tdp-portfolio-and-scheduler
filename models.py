from datetime import timezone

from sqlalchemy.dialects.postgresql import JSONB

from extensions import db

APPOINTMENT_STATUSES = ("pending", "confirmed", "cancelled")
NOTIFICATION_STATUSES = ("pending", "sent", "failed")
NOTIFICATION_CHANNELS = ("sms", "email")

# Allowed appointment status changes: current status -> statuses it may move to.
APPOINTMENT_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"cancelled"},
    "cancelled": set(),
}

# JSONB on Postgres, plain JSON elsewhere (SQLite in tests).
JsonType = db.JSON().with_variant(JSONB(), "postgresql")


def _iso(value):
    if value is None:
        return None
    # Note: If using SQLite instead of Postgres, it drops tzinfo; everything is stored in UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _coord(value):
    return float(value) if value is not None else None


class Lead(db.Model):
    __tablename__ = "leads"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Text, nullable=False)
    email = db.Column(db.Text, nullable=False)
    phone = db.Column(db.Text)
    project_type = db.Column(db.Text, nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), server_default=db.func.now())

    appointments = db.relationship("Appointment", back_populates="lead")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "phone": self.phone,
            "project_type": self.project_type,
            "message": self.message,
            "created_at": _iso(self.created_at),
        }


class Appointment(db.Model):
    __tablename__ = "appointments"
    __table_args__ = (
        db.CheckConstraint(
            "latitude IS NULL OR (latitude BETWEEN -90 AND 90)",
            name="ck_appointments_latitude_range",
        ),
        db.CheckConstraint(
            "longitude IS NULL OR (longitude BETWEEN -180 AND 180)",
            name="ck_appointments_longitude_range",
        ),
        db.CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)",
            name="ck_appointments_lat_lng_together",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(
        db.Integer,
        db.ForeignKey("leads.id", ondelete="SET NULL"),
        index=True,
    )
    client_name = db.Column(db.Text, nullable=False)
    client_email = db.Column(db.Text, nullable=False)
    client_phone = db.Column(db.Text)
    project_type = db.Column(db.Text, nullable=False)
    requested_start = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    notes = db.Column(db.Text)
    status = db.Column(
        db.Enum(
            *APPOINTMENT_STATUSES,
            name="appointment_status",
            native_enum=False,
            create_constraint=True,
            length=20,
        ),
        nullable=False,
        server_default="pending",
    )

    # Job-site location. lat/lng are filled by geocoding.geocode() on submit
    # and feed the Maps Embed iframe later.
    address = db.Column(db.Text)
    latitude = db.Column(db.Numeric(9, 6))
    longitude = db.Column(db.Numeric(9, 6))
    geocoded_at = db.Column(db.DateTime(timezone=True))
    # Google's cleaned-up address, and whether the pin is only approximate
    # (see geocoding.GeocodeResult). Both are null until geocoded.
    geocoded_address = db.Column(db.Text)
    geocode_approximate = db.Column(db.Boolean)

    # ID of this appointment's event on the business Google Calendar, set
    # while the appointment is confirmed (see calendar_sync.py).
    google_event_id = db.Column(db.Text)

    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )

    lead = db.relationship("Lead", back_populates="appointments")
    notifications = db.relationship("Notification", back_populates="appointment")

    def to_dict(self):
        return {
            "id": self.id,
            "lead_id": self.lead_id,
            "client_name": self.client_name,
            "client_email": self.client_email,
            "client_phone": self.client_phone,
            "project_type": self.project_type,
            "requested_start": _iso(self.requested_start),
            "notes": self.notes,
            "status": self.status,
            "address": self.address,
            "latitude": _coord(self.latitude),
            "longitude": _coord(self.longitude),
            "geocoded_at": _iso(self.geocoded_at),
            "geocoded_address": self.geocoded_address,
            "geocode_approximate": self.geocode_approximate,
            "google_event_id": self.google_event_id,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }


class Notification(db.Model):
    __tablename__ = "notifications"
    __table_args__ = (
        db.Index("ix_notifications_status_created_at", "status", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    channel = db.Column(
        db.Enum(
            *NOTIFICATION_CHANNELS,
            name="notification_channel",
            native_enum=False,
            create_constraint=True,
            length=10,
        ),
        nullable=False,
    )
    recipient = db.Column(db.Text, nullable=False)
    # Provider-agnostic message description, e.g.
    # {"template": "appointment_requested", "appointment_id": 7, ...}.
    # The sender for each provider turns this into an SMS body or email.
    payload = db.Column(JsonType, nullable=False, default=dict)
    status = db.Column(
        db.Enum(
            *NOTIFICATION_STATUSES,
            name="notification_status",
            native_enum=False,
            create_constraint=True,
            length=20,
        ),
        nullable=False,
        server_default="pending",
    )
    provider = db.Column(db.String(50))
    provider_message_id = db.Column(db.Text)
    error = db.Column(db.Text)
    attempts = db.Column(db.Integer, nullable=False, server_default="0")
    appointment_id = db.Column(
        db.Integer,
        db.ForeignKey("appointments.id", ondelete="SET NULL"),
        index=True,
    )
    lead_id = db.Column(
        db.Integer,
        db.ForeignKey("leads.id", ondelete="SET NULL"),
        index=True,
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
    sent_at = db.Column(db.DateTime(timezone=True))

    appointment = db.relationship("Appointment", back_populates="notifications")
    lead = db.relationship("Lead")


class AdminUser(db.Model):
    """A staff login for the owner dashboard (see admin_auth.py).

    Created with `flask create-admin`. Sign-in needs the password and a
    6-digit code from an authenticator app (TOTP).
    """

    __tablename__ = "admin_users"
    __table_args__ = (db.UniqueConstraint("username", name="uq_admin_users_username"),)

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.Text, nullable=False)
    password_hash = db.Column(db.Text, nullable=False)
    # Base32 TOTP secret shared with the authenticator app.
    totp_secret = db.Column(db.Text, nullable=False)
    # Last 30-second time step whose code was accepted; a code is never accepted twice.
    last_totp_step = db.Column(db.BigInteger)
    failed_logins = db.Column(db.Integer, nullable=False, server_default="0")
    locked_until = db.Column(db.DateTime(timezone=True))
    # Bumped on reset; sessions carrying an older value are signed out.
    session_version = db.Column(db.Integer, nullable=False, server_default="1")
    last_login_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=db.func.now())
