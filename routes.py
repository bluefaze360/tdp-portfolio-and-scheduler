import hmac
from datetime import date, datetime, time, timedelta, timezone
from functools import wraps

# Front-end imports
from flask import Blueprint, current_app, jsonify, render_template, request

# Local imports
import geocoding
from calendar_sync import try_sync_appointment
from catalog import PORTFOLIO_PROJECTS, SERVICES
from extensions import db
from models import APPOINTMENT_STATUSES, APPOINTMENT_TRANSITIONS, Appointment, Lead
from notifications import queue_notification

bp = Blueprint("main", __name__)


def _blank(value):
    return not isinstance(value, str) or not value.strip()


def _optional_str(payload, field):
    """Return a stripped string or None. Raises ValueError for non-strings."""
    value = payload.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("must be a string")
    return value.strip() or None


def _validation_error(missing=None, invalid=None):
    if missing:
        return jsonify({"error": "Missing required fields", "missing": missing}), 400
    return jsonify({"error": "Invalid fields", "invalid": invalid}), 400


def require_admin_token(view):
    """Placeholder auth for staff-only endpoints until the sponsor's auth exists.

    Expects `Authorization: Bearer <ADMIN_API_TOKEN>`. If no token is
    configured the endpoint is disabled rather than left open.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = current_app.config.get("ADMIN_API_TOKEN")
        if not expected:
            return jsonify({"error": "Admin API is not configured"}), 503
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            return jsonify({"error": "Unauthorized"}), 401
        return view(*args, **kwargs)

    return wrapper


@bp.route("/")
def home():
    return render_template("index.html", services=SERVICES)


@bp.route("/api/services")
def services():
    return jsonify(SERVICES)


@bp.route("/schedule")
def schedule_page():
    return render_template("schedule.html", services=SERVICES)


@bp.route("/portfolio")
def portfolio():
    return render_template("portfolio.html")


@bp.route("/api/portfolio")
def portfolio_projects():
    return jsonify(PORTFOLIO_PROJECTS)


@bp.route("/api/schedule")
def schedule_availability():
    date_value = request.args.get("date", "").strip()
    try:
        selected_date = date.fromisoformat(date_value)
        offset_minutes = int(request.args.get("utc_offset", "0"))
        if not -840 <= offset_minutes <= 840:
            raise ValueError
    except ValueError:
        return jsonify({"error": "A valid date and timezone offset are required"}), 400

    local_timezone = timezone(timedelta(minutes=-offset_minutes))
    start = datetime.combine(selected_date, time.min, tzinfo=local_timezone).astimezone(timezone.utc)
    end = datetime.combine(
        selected_date + timedelta(days=1), time.min, tzinfo=local_timezone
    ).astimezone(timezone.utc)
    appointments = Appointment.query.filter(
        Appointment.requested_start >= start,
        Appointment.requested_start < end,
        Appointment.status != "cancelled",
    ).all()
    booked_times = []
    for appointment in appointments:
        requested_start = appointment.requested_start
        if requested_start.tzinfo is None:
            requested_start = requested_start.replace(tzinfo=timezone.utc)
        booked_times.append(requested_start.astimezone(local_timezone).strftime("%H:%M"))
    return jsonify({"date": date_value, "booked_times": booked_times})


@bp.route("/api/contact", methods=["POST"])
def contact():
    payload = request.get_json(silent=True) or {}
    required_fields = ["name", "email", "project_type", "message"]

    missing = [field for field in required_fields if _blank(payload.get(field))]
    if missing:
        return _validation_error(missing=missing)

    invalid = {}
    try:
        phone = _optional_str(payload, "phone")
    except ValueError as exc:
        invalid["phone"] = str(exc)
    project_type = payload["project_type"].strip()
    if project_type not in SERVICES:
        invalid["project_type"] = "must be one of the listed services"
    if invalid:
        return _validation_error(invalid=invalid)

    db.session.add(
        Lead(
            name=payload["name"].strip(),
            email=payload["email"].strip(),
            phone=phone,
            project_type=project_type,
            message=payload["message"].strip(),
        )
    )
    db.session.commit()

    return jsonify({"message": "Thanks! We will contact you soon."}), 201


def _parse_requested_start(value):
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("must be an ISO 8601 datetime")
    if parsed.tzinfo is None:
        raise ValueError("must include a timezone offset, e.g. 2026-10-05T09:00:00-07:00")
    parsed = parsed.astimezone(timezone.utc)
    if parsed <= datetime.now(timezone.utc):
        raise ValueError("must be in the future")
    return parsed


def _queue_appointment_notifications(appointment, template):
    details = appointment.to_dict()
    payload = {"template": template} | {
        key: details[key]
        for key in ("client_name", "requested_start", "project_type", "address")
    }
    payload["appointment_id"] = appointment.id
    queue_notification("email", appointment.client_email, payload, appointment=appointment)
    if appointment.client_phone:
        queue_notification("sms", appointment.client_phone, payload, appointment=appointment)


@bp.route("/api/appointments", methods=["POST"])
def create_appointment():
    payload = request.get_json(silent=True) or {}
    required_fields = ["client_name", "client_email", "project_type", "requested_start"]

    missing = [field for field in required_fields if _blank(payload.get(field))]
    if missing:
        return _validation_error(missing=missing)

    invalid = {}
    optional = {}
    for field in ("client_phone", "notes", "address"):
        try:
            optional[field] = _optional_str(payload, field)
        except ValueError as exc:
            invalid[field] = str(exc)

    project_type = payload["project_type"].strip()
    if project_type not in SERVICES:
        invalid["project_type"] = "must be one of the listed services"

    requested_start = None
    try:
        requested_start = _parse_requested_start(payload["requested_start"])
    except ValueError as exc:
        invalid["requested_start"] = str(exc)

    lead_id = payload.get("lead_id")
    if lead_id is not None:
        # bool is a subclass of int; reject it explicitly.
        if not isinstance(lead_id, int) or isinstance(lead_id, bool):
            invalid["lead_id"] = "must be an integer"
        elif db.session.get(Lead, lead_id) is None:
            invalid["lead_id"] = "no lead with that id"

    if invalid:
        return _validation_error(invalid=invalid)

    appointment = Appointment(
        lead_id=lead_id,
        client_name=payload["client_name"].strip(),
        client_email=payload["client_email"].strip(),
        client_phone=optional["client_phone"],
        project_type=project_type,
        requested_start=requested_start,
        notes=optional["notes"],
        address=optional["address"],
        status="pending",
    )

    if appointment.address:
        coords = geocoding.geocode(appointment.address)
        if coords is not None:
            appointment.latitude, appointment.longitude = coords
            appointment.geocoded_at = datetime.now(timezone.utc)

    db.session.add(appointment)
    db.session.flush()  # assigns appointment.id for the notification payload
    _queue_appointment_notifications(appointment, "appointment_requested")
    db.session.commit()

    return jsonify(appointment.to_dict()), 201


@bp.route("/api/appointments", methods=["GET"])
@require_admin_token
def list_appointments():
    query = Appointment.query.order_by(Appointment.requested_start)
    status = request.args.get("status")
    if status is not None:
        if status not in APPOINTMENT_STATUSES:
            return _validation_error(invalid={"status": f"must be one of {list(APPOINTMENT_STATUSES)}"})
        query = query.filter_by(status=status)
    return jsonify([appointment.to_dict() for appointment in query.all()])


@bp.route("/api/appointments/<int:appointment_id>", methods=["GET"])
@require_admin_token
def get_appointment(appointment_id):
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return jsonify({"error": "Appointment not found"}), 404
    return jsonify(appointment.to_dict())


@bp.route("/api/appointments/<int:appointment_id>", methods=["PATCH"])
@require_admin_token
def update_appointment_status(appointment_id):
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return jsonify({"error": "Appointment not found"}), 404

    payload = request.get_json(silent=True) or {}
    new_status = payload.get("status")
    if new_status not in APPOINTMENT_STATUSES:
        return _validation_error(invalid={"status": f"must be one of {list(APPOINTMENT_STATUSES)}"})
    if new_status not in APPOINTMENT_TRANSITIONS[appointment.status]:
        return (
            jsonify({"error": f"Cannot change status from {appointment.status} to {new_status}"}),
            409,
        )

    appointment.status = new_status
    _queue_appointment_notifications(appointment, f"appointment_{new_status}")
    db.session.commit()
    # After the commit, so a Calendar outage never blocks the status change.
    try_sync_appointment(appointment)

    return jsonify(appointment.to_dict())
