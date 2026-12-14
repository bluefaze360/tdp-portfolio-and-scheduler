"""Outbound SMS/email queue.

queue_notification() writes a `pending` row; dispatch_pending() sends them.
Email goes out over SMTP (email_sender.py) once SMTP_HOST is configured.
SMS is still stubbed: get_sender("sms") returns None, so SMS rows stay
pending. Wiring Twilio means implementing a class with the NotificationSender
shape and returning it from get_sender().
"""

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Protocol

from flask import current_app

from extensions import db
from models import NOTIFICATION_CHANNELS, Notification

log = logging.getLogger(__name__)


class NotificationSender(Protocol):
    name: str

    def send(self, notification: Notification) -> str:
        """Deliver the notification and return the provider's message id.

        Raise an exception on failure.
        """


def queue_notification(channel, recipient, payload, *, appointment=None, lead=None):
    """Add a pending notification to the session. The caller commits."""
    notification = Notification(
        channel=channel,
        recipient=recipient,
        payload=payload,
        status="pending",
        attempts=0,
        appointment=appointment,
        lead=lead,
    )
    db.session.add(notification)
    return notification


def get_sender(channel):
    """Return the sender for a channel, or None if it isn't configured.

    SMS is not wired up yet (Twilio is deferred).
    """
    if channel == "email":
        from email_sender import SmtpEmailSender

        return SmtpEmailSender.from_config(current_app.config)
    return None


def dispatch(notification, sender):
    """Send one notification and record the outcome. Returns True if sent."""
    notification.attempts = (notification.attempts or 0) + 1
    notification.provider = sender.name
    try:
        notification.provider_message_id = sender.send(notification)
    except Exception as exc:  # provider errors are recorded, not raised
        notification.status = "failed"
        notification.error = str(exc)
        return False
    notification.status = "sent"
    notification.error = None
    notification.sent_at = datetime.now(timezone.utc)
    return True


def dispatch_pending(limit=50):
    """Try to send pending notifications, oldest first. Returns the number sent.

    Only channels with a configured sender are selected, so unsendable rows
    (e.g. SMS while Twilio is deferred) can't crowd out sendable ones.
    """
    senders = {channel: get_sender(channel) for channel in NOTIFICATION_CHANNELS}
    senders = {channel: sender for channel, sender in senders.items() if sender is not None}
    if not senders:
        return 0
    # SKIP LOCKED (Postgres) lets several workers run this at once without
    # sending the same row twice; SQLite ignores it.
    pending = (
        Notification.query.filter(
            Notification.status == "pending",
            Notification.channel.in_(senders),
        )
        .order_by(Notification.created_at, Notification.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .all()
    )
    sent = 0
    for notification in pending:
        sent += dispatch(notification, senders[notification.channel])
    db.session.commit()
    return sent


def run_dispatch_once(app):
    """One background pass: send what's pending and retry calendar syncs.

    Never lets an error escape, so the background thread keeps running.
    """
    from calendar_sync import sync_pending_appointments

    with app.app_context():
        for name, job in (("Notification dispatch", dispatch_pending),
                          ("Calendar sync", sync_pending_appointments)):
            try:
                done = job()
                if done:
                    log.info("%s: %d item(s)", name, done)
            except Exception:
                log.exception("%s failed", name)
                db.session.rollback()
        db.session.remove()


def start_dispatch_worker(app, interval):
    """Run dispatch_pending() every `interval` seconds in a daemon thread.

    Each gunicorn worker starts its own thread; SKIP LOCKED in
    dispatch_pending() keeps them from sending the same row twice.
    """

    def loop():
        while True:
            time.sleep(interval)
            run_dispatch_once(app)

    thread = threading.Thread(target=loop, name="notification-dispatch", daemon=True)
    thread.start()
    return thread
