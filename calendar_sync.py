"""One-way sync of appointments to the business's Google Calendar.

Confirmed appointment  -> an event is created on the calendar.
Cancelled appointment  -> its event is deleted.

The app only writes to the calendar; it never reads it, so events Sebastian
adds by hand do not block booking times (that would be a two-way sync).

Auth uses a Google service account. Setup:
  1. In Google Cloud, enable the Google Calendar API and create a service
     account; download its JSON key (never commit it).
  2. Share the business calendar with the service account's email address,
     with "Make changes to events" permission.
  3. Set GOOGLE_SERVICE_ACCOUNT_FILE (path to the key) and GOOGLE_CALENDAR_ID
     (the calendar's ID, shown under Settings > Integrate calendar).
If either is unset, get_calendar_client() returns None and nothing syncs.

Calendar errors never fail a request: they are logged, and
sync_pending_appointments() (run by the background worker and the
`sync-calendar` CLI command) retries anything left out of sync.
"""

import logging
from datetime import timedelta, timezone
from urllib.parse import quote

from flask import current_app

from extensions import db
from models import Appointment

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
API_BASE = "https://www.googleapis.com/calendar/v3/calendars"


class CalendarError(Exception):
    pass


class GoogleCalendarClient:
    def __init__(self, calendar_id, session, timeout=15):
        self.calendar_id = calendar_id
        self.session = session  # google.auth.transport.requests.AuthorizedSession
        self.timeout = timeout

    @classmethod
    def from_config(cls, config):
        key_file = config.get("GOOGLE_SERVICE_ACCOUNT_FILE")
        calendar_id = config.get("GOOGLE_CALENDAR_ID")
        if not key_file or not calendar_id:
            return None
        # Imported here so the app runs without google-auth installed/configured.
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account

        credentials = service_account.Credentials.from_service_account_file(key_file, scopes=SCOPES)
        return cls(calendar_id, AuthorizedSession(credentials))

    def _events_url(self, event_id=None):
        url = f"{API_BASE}/{quote(self.calendar_id, safe='')}/events"
        return f"{url}/{event_id}" if event_id else url

    def create_event(self, event_id, body):
        """Create an event with our own ID. Creating one that already exists
        (e.g. a retry after a crash) counts as success."""
        response = self.session.post(
            self._events_url(), json=dict(body, id=event_id), timeout=self.timeout
        )
        if response.status_code == 409:
            return event_id
        if response.status_code >= 400:
            raise CalendarError(f"create failed ({response.status_code}): {response.text[:300]}")
        return response.json()["id"]

    def delete_event(self, event_id):
        """Delete an event. Already deleted (404/410) counts as success."""
        response = self.session.delete(self._events_url(event_id), timeout=self.timeout)
        if response.status_code in (404, 410) or response.status_code < 400:
            return
        raise CalendarError(f"delete failed ({response.status_code}): {response.text[:300]}")


def get_calendar_client():
    """Return a client for the configured calendar, or None if not configured."""
    return GoogleCalendarClient.from_config(current_app.config)


def event_id_for(appointment):
    """Deterministic event ID, so retries never create duplicates.

    Google allows only a-v and 0-9. The created_at timestamp keeps IDs from
    two databases (e.g. local dev and production) apart if they share a calendar.
    """
    created = appointment.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return f"tdp{appointment.id}a{int(created.timestamp())}"


def event_body(appointment, duration_minutes, business_timezone):
    start = appointment.requested_start
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    end = start + timedelta(minutes=duration_minutes)
    lines = [
        f"Client: {appointment.client_name}",
        f"Email: {appointment.client_email}",
    ]
    if appointment.client_phone:
        lines.append(f"Phone: {appointment.client_phone}")
    if appointment.notes:
        lines.append(f"Notes: {appointment.notes}")
    lines.append(f"Appointment #{appointment.id}")
    body = {
        "summary": f"Consultation: {appointment.client_name} ({appointment.project_type})",
        "description": "\n".join(lines),
        "start": {"dateTime": start.isoformat(), "timeZone": business_timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": business_timezone},
    }
    if appointment.address:
        body["location"] = appointment.address
    return body


def needs_sync(appointment):
    if appointment.status == "confirmed":
        return appointment.google_event_id is None
    if appointment.status == "cancelled":
        return appointment.google_event_id is not None
    return False


def sync_appointment(appointment, client):
    """Bring one appointment's calendar event in line with its status.

    Raises CalendarError (or a network error) on failure; the caller commits.
    """
    if not needs_sync(appointment):
        return False
    if appointment.status == "confirmed":
        config = current_app.config
        appointment.google_event_id = client.create_event(
            event_id_for(appointment),
            event_body(
                appointment,
                config.get("APPOINTMENT_DURATION_MINUTES", 60),
                config.get("BUSINESS_TIMEZONE", "America/Los_Angeles"),
            ),
        )
    else:
        client.delete_event(appointment.google_event_id)
        appointment.google_event_id = None
    return True


def try_sync_appointment(appointment):
    """Sync right after a status change. Never raises; failures are retried later."""
    try:
        client = get_calendar_client()
        if client is not None and sync_appointment(appointment, client):
            db.session.commit()
    except Exception:
        db.session.rollback()
        log.exception("Calendar sync failed for appointment %s; will retry", appointment.id)


def sync_pending_appointments(limit=50):
    """Sync every appointment whose calendar event is missing or stale.

    Returns the number synced. Per-appointment failures are logged and skipped.
    """
    client = get_calendar_client()
    if client is None:
        return 0
    candidates = (
        Appointment.query.filter(
            db.or_(
                db.and_(Appointment.status == "confirmed", Appointment.google_event_id.is_(None)),
                db.and_(Appointment.status == "cancelled", Appointment.google_event_id.is_not(None)),
            )
        )
        .order_by(Appointment.id)
        .limit(limit)
        .all()
    )
    synced = 0
    for appointment in candidates:
        try:
            sync_appointment(appointment, client)
            db.session.commit()
            synced += 1
        except Exception:
            db.session.rollback()
            log.exception("Calendar sync failed for appointment %s", appointment.id)
    return synced
