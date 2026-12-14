"""Email delivery over SMTP.

SmtpEmailSender implements the NotificationSender shape from notifications.py.
It turns a notification's payload ({"template": ..., "client_name": ..., ...})
into a plain-text email and sends it through the configured SMTP server.

Configured with SMTP_* environment variables (see README). If SMTP_HOST is
unset, from_config() returns None and email notifications stay pending.

Note: Render's free tier blocks outbound SMTP ports 25/465/587; a paid
instance is required. Switching to an HTTPS email API later means writing
another class with the same name/send() shape and returning it from
notifications.get_sender().
"""

import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from zoneinfo import ZoneInfo

# template -> (subject, body). Bodies are str.format templates; {where} is
# either "" or " at <address>".
TEMPLATES = {
    "appointment_requested": (
        "We received your consultation request",
        "Hi {client_name},\n\n"
        "Thanks for reaching out to {business}. We received your request for a "
        "{project_type} consultation on {when}{where}.\n\n"
        "This is not a confirmation yet. We will email you again once your "
        "appointment is confirmed.\n\n"
        "{business}",
    ),
    "appointment_confirmed": (
        "Your consultation is confirmed",
        "Hi {client_name},\n\n"
        "Your {project_type} consultation with {business} is confirmed for "
        "{when}{where}.\n\n"
        "If you need to reschedule, reply to this email.\n\n"
        "{business}",
    ),
    "appointment_cancelled": (
        "Your consultation has been cancelled",
        "Hi {client_name},\n\n"
        "Your {project_type} consultation with {business} on {when} has been "
        "cancelled.\n\n"
        "If this is unexpected, or you would like to book another time, reply "
        "to this email or request a new appointment on our website.\n\n"
        "{business}",
    ),
    "appointment_upcoming": (
            "Your consultation is coming up",
            "Hi {client_name},\n\n"
            "Your {project_type} consultation with {business} on {when} is coming up.\n\n"
            "If you need to reschedule, reply to this email.\n\n"
            "{business}",
    ),
    # Sent to OWNER_EMAIL, not the client.
    "lead_received": (
        "New contact form lead",
        "{client_name} sent a message through the contact form.\n\n"
        "Project: {project_type}\n"
        "Email: {client_email}\n"
        "Phone: {client_phone}\n\n"
        "Message:\n{message}\n\n"
        "Reply to this email to answer them, or see all leads on the owner "
        "dashboard.",
    ),
}


def format_local_time(iso_value, tz):
    """'2099-05-01T16:00:00+00:00' -> 'Friday, May 1, 2099 at 9:00 AM PDT'."""
    value = datetime.fromisoformat(iso_value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    local = value.astimezone(tz)
    hour = local.hour % 12 or 12
    return f"{local:%A, %B} {local.day}, {local.year} at {hour}:{local:%M %p %Z}"


def render_email(payload, business, tz):
    """Return (subject, body) for a notification payload.

    Raises ValueError for an unknown template, which dispatch() records as a
    failed notification.
    """
    template = payload.get("template")
    if template not in TEMPLATES:
        raise ValueError(f"No email template named {template!r}")
    subject, body = TEMPLATES[template]
    address = payload.get("address")
    requested_start = payload.get("requested_start")
    body = body.format(
        business=business,
        client_name=payload.get("client_name") or "there",
        project_type=payload.get("project_type") or "painting",
        when=format_local_time(requested_start, tz) if requested_start else "",
        where=f" at {address}" if address else "",
        client_email=payload.get("client_email") or "",
        client_phone=payload.get("client_phone") or "not given",
        message=payload.get("message") or "",
    )
    return f"{subject} - {business}", body


class SmtpEmailSender:
    name = "smtp"

    def __init__(self, host, port, username, password, from_address,
                 business="The Duck Painting", timezone_name="America/Los_Angeles",
                 timeout=15):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.from_address = from_address
        self.business = business
        self.tz = ZoneInfo(timezone_name)
        self.timeout = timeout

    @classmethod
    def from_config(cls, config):
        """Build a sender from app config, or return None if SMTP isn't set up."""
        host = config.get("SMTP_HOST")
        if not host:
            return None
        username = config.get("SMTP_USERNAME")
        return cls(
            host=host,
            port=int(config.get("SMTP_PORT") or 587),
            username=username,
            password=config.get("SMTP_PASSWORD"),
            from_address=config.get("EMAIL_FROM") or username,
            business=config.get("BUSINESS_NAME") or "The Duck Painting",
            timezone_name=config.get("BUSINESS_TIMEZONE") or "America/Los_Angeles",
        )

    def build_message(self, notification):
        subject, body = render_email(notification.payload, self.business, self.tz)
        message = EmailMessage()
        message["From"] = formataddr((self.business, self.from_address))
        message["To"] = notification.recipient
        message["Subject"] = subject
        # Lead alerts: replying goes to the person who filled in the form.
        reply_to = notification.payload.get("reply_to")
        if reply_to and "\r" not in reply_to and "\n" not in reply_to:
            message["Reply-To"] = reply_to
        message["Message-ID"] = make_msgid(domain=self.from_address.rpartition("@")[2] or None)
        message.set_content(body)
        return message

    def send(self, notification):
        """Send one email. Returns its Message-ID; raises on any failure."""
        message = self.build_message(notification)
        if self.port == 465:  # implicit TLS
            smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout)
        else:  # 587: plain connection upgraded with STARTTLS
            smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        with smtp as server:
            if self.port != 465:
                server.starttls()
            if self.username:
                server.login(self.username, self.password or "")
            server.send_message(message)
        return message["Message-ID"]
