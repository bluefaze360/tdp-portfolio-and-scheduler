"""Staff sign-in for the owner dashboard.

Signing in takes three things: a username, a password, and the current
6-digit code from an authenticator app (TOTP, RFC 6238). Accounts are made
with `flask create-admin` (see admin_cli.py); there is no sign-up page.

Protections:
- Passwords are stored only as salted hashes (Werkzeug's scrypt).
- Each authenticator code is accepted once, so an observed code can't be replayed.
- MAX_FAILED_LOGINS wrong attempts lock the account for LOCKOUT.
- The session cookie is signed with SECRET_KEY, HttpOnly, SameSite=Lax, and
  Secure in production. It expires after PERMANENT_SESSION_LIFETIME.
- Changes made from the dashboard must send the session's CSRF token.
- `flask reset-admin` bumps session_version, signing out existing sessions.

Without SECRET_KEY, admin sign-in is disabled rather than left open.
"""

import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

import pyotp
from flask import current_app, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from models import AdminUser

MAX_FAILED_LOGINS = 5
LOCKOUT = timedelta(minutes=15)
TOTP_INTERVAL = 30
MIN_PASSWORD_LENGTH = 12

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SESSION_USER_KEY = "admin_user_id"
SESSION_VERSION_KEY = "admin_session_version"
CSRF_KEY = "csrf_token"

# Checked when the username doesn't exist, so the response takes as long as
# a real password check and doesn't reveal which usernames are real.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


class LoginError(Exception):
    """Raised by authenticate(); the message is safe to show on the login page."""


def _now():
    return datetime.now(timezone.utc)


def _aware(value):
    # SQLite (used in tests) drops tzinfo; everything is stored in UTC.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _same(a, b):
    return hmac.compare_digest(str(a).encode(), str(b).encode())


def admin_enabled():
    return bool(current_app.config.get("SECRET_KEY"))


def normalize_username(username):
    return (username or "").strip().lower()


def hash_password(password):
    return generate_password_hash(password)


def new_totp_secret():
    return pyotp.random_base32()


def totp_uri(user_or_username, secret, issuer):
    name = getattr(user_or_username, "username", user_or_username)
    return pyotp.TOTP(secret).provisioning_uri(name=name, issuer_name=issuer)


def code_matches(secret, code, at=None):
    """Check a code against a secret without recording it (used during setup)."""
    return _matching_step(secret, code, at) is not None


def _matching_step(secret, code, at=None, after_step=None):
    """Return the time step `code` is valid for, allowing one step of clock drift."""
    code = (code or "").replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    current = int((time.time() if at is None else at) // TOTP_INTERVAL)
    for step in (current - 1, current, current + 1):
        if after_step is not None and step <= after_step:
            continue  # this code (or an older one) was already used
        if _same(totp.at(step * TOTP_INTERVAL), code):
            return step
    return None


def authenticate(username, password, code):
    """Return the AdminUser for valid credentials, or raise LoginError."""
    generic = LoginError("Incorrect username, password, or code.")
    user = AdminUser.query.filter_by(username=normalize_username(username)).first()
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        raise generic

    now = _now()
    locked_until = _aware(user.locked_until)
    if locked_until and locked_until > now:
        raise LoginError("Too many failed attempts. Try again in a few minutes.")

    password_ok = check_password_hash(user.password_hash, password or "")
    step = _matching_step(user.totp_secret, code, after_step=user.last_totp_step)

    if not password_ok or step is None:
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until = now + LOCKOUT
            user.failed_logins = 0
        db.session.commit()
        raise generic

    user.last_totp_step = step
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    db.session.commit()
    return user


def log_in(user):
    # Start from an empty session so nothing from before sign-in carries over.
    session.clear()
    session.permanent = True
    session[SESSION_USER_KEY] = user.id
    session[SESSION_VERSION_KEY] = user.session_version
    session[CSRF_KEY] = secrets.token_urlsafe(32)


def log_out():
    session.clear()


def current_admin():
    """The signed-in AdminUser, or None. Re-checked against the DB every request."""
    if not admin_enabled():
        return None
    user_id = session.get(SESSION_USER_KEY)
    if user_id is None:
        return None
    user = db.session.get(AdminUser, user_id)
    if user is None or session.get(SESSION_VERSION_KEY) != user.session_version:
        session.clear()
        return None
    return user


def csrf_token():
    return session.get(CSRF_KEY, "")


def csrf_valid(supplied):
    expected = session.get(CSRF_KEY)
    return bool(expected) and bool(supplied) and _same(supplied, expected)


def require_admin(view):
    """Allow a signed-in admin session (with CSRF token for changes) or the API token.

    The API token (`Authorization: Bearer <ADMIN_API_TOKEN>`) is for scripts.
    If it isn't configured, token requests get 503 rather than being let in.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_admin() is not None:
            if request.method not in SAFE_METHODS and not csrf_valid(request.headers.get("X-CSRF-Token")):
                return jsonify({"error": "Missing or invalid CSRF token"}), 403
            return view(*args, **kwargs)

        expected = current_app.config.get("ADMIN_API_TOKEN")
        if not expected:
            return jsonify({"error": "Admin API is not configured"}), 503
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if not _same(supplied, expected):
            return jsonify({"error": "Unauthorized"}), 401
        return view(*args, **kwargs)

    return wrapper
