"""Outbound SMS/email queue.

Queuing is functional: queue_notification() writes a `pending` row. Delivery
is stubbed: get_sender() returns no provider yet, so dispatch_pending() leaves
rows pending. Wiring Twilio (or an email provider) means implementing a class
with the NotificationSender shape and returning it from get_sender().
"""

from datetime import datetime, timezone
from typing import Protocol

from extensions import db
from models import Notification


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
    """Return the sender for a channel. STUB: no providers are wired up yet."""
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
    """Try to send pending notifications, oldest first. Returns the number sent."""
    pending = (
        Notification.query.filter_by(status="pending")
        .order_by(Notification.created_at, Notification.id)
        .limit(limit)
        .all()
    )
    sent = 0
    for notification in pending:
        sender = get_sender(notification.channel)
        if sender is None:
            continue
        sent += dispatch(notification, sender)
    db.session.commit()
    return sent
