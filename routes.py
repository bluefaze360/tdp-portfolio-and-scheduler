import logging
from datetime import date, datetime, time, timedelta, timezone

# Front-end imports
from flask import Blueprint, current_app, jsonify, render_template, request

# Local imports
import geocoding
from admin_auth import require_admin
import calendar_sync
from calendar_sync import try_sync_appointment
from catalog import PORTFOLIO_PROJECTS, SERVICES
from extensions import db
from models import APPOINTMENT_STATUSES, APPOINTMENT_TRANSITIONS, Appointment, Lead, Notification
from notifications import queue_notification

bp = Blueprint("main", __name__)
log = logging.getLogger(__name__)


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

    lead = Lead(
        name=payload["name"].strip(),
        email=payload["email"].strip(),
        phone=phone,
        project_type=project_type,
        message=payload["message"].strip(),
    )
    db.session.add(lead)
    db.session.flush()  # assigns lead.id for the notification payload
    owner_email = current_app.config.get("OWNER_EMAIL")
    if owner_email:
        queue_notification("email", owner_email, {
            "template": "lead_received",
            "lead_id": lead.id,
            "client_name": lead.name,
            "client_email": lead.email,
            "client_phone": lead.phone,
            "project_type": lead.project_type,
            "message": lead.message,
            "reply_to": lead.email,
        }, lead=lead)
    db.session.commit()

    return jsonify({"message": "Thanks! We will contact you soon."}), 201


@bp.route("/api/leads", methods=["GET"])
@require_admin
def list_leads():
    leads = Lead.query.order_by(Lead.created_at.desc(), Lead.id.desc()).all()
    return jsonify([lead.to_dict() for lead in leads])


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
    if optional.get("address") and len(optional["address"]) > geocoding.MAX_ADDRESS_LENGTH:
        invalid["address"] = f"must be at most {geocoding.MAX_ADDRESS_LENGTH} characters"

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
        result = geocoding.geocode(appointment.address)
        if result is not None:
            geocoding.apply_geocode(appointment, result)

    db.session.add(appointment)
    db.session.flush()  # assigns appointment.id for the notification payload
    _queue_appointment_notifications(appointment, "appointment_requested")
    db.session.commit()

    return jsonify(appointment.to_dict()), 201


@bp.route("/api/appointments", methods=["GET"])
@require_admin
def list_appointments():
    query = Appointment.query.order_by(Appointment.requested_start)
    status = request.args.get("status")
    if status is not None:
        if status not in APPOINTMENT_STATUSES:
            return _validation_error(invalid={"status": f"must be one of {list(APPOINTMENT_STATUSES)}"})
        query = query.filter_by(status=status)
    return jsonify([appointment.to_dict() for appointment in query.all()])


@bp.route("/api/appointments/<int:appointment_id>", methods=["GET"])
@require_admin
def get_appointment(appointment_id):
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return jsonify({"error": "Appointment not found"}), 404
    return jsonify(appointment.to_dict())


@bp.route("/api/appointments/<int:appointment_id>", methods=["PATCH"])
@require_admin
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


@bp.route("/api/appointments/<int:appointment_id>", methods=["DELETE"])
@require_admin
def delete_appointment(appointment_id):
    """Permanently remove an appointment, e.g. a test booking.

    Sends no email. Its notifications (sent or queued) are removed with it,
    and its Google Calendar event is deleted first; if that fails, nothing
    is deleted so the event isn't left orphaned.
    """
    appointment = db.session.get(Appointment, appointment_id)
    if appointment is None:
        return jsonify({"error": "Appointment not found"}), 404

    if appointment.google_event_id:
        try:
            client = calendar_sync.get_calendar_client()
            if client is not None:
                client.delete_event(appointment.google_event_id)
        except Exception:
            log.exception("Calendar event delete failed for appointment %s", appointment_id)
            return (
                jsonify({"error": "Couldn't remove the Google Calendar event, so the appointment was kept. Try again."}),
                502,
            )

    Notification.query.filter_by(appointment_id=appointment_id).delete(synchronize_session=False)
    db.session.delete(appointment)
    db.session.commit()
    return "", 204
