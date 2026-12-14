"""CLI commands for owner-dashboard logins.

  flask --app app create-admin <username>   new login (password + authenticator)
  flask --app app reset-admin <username>    new password + authenticator, signs out sessions
  flask --app app delete-admin <username>
  flask --app app list-admins

To manage production logins, run these locally with DATABASE_URL set to the
production database's external URL.
"""

import click
from flask import current_app

from admin_auth import (
    MIN_PASSWORD_LENGTH,
    code_matches,
    hash_password,
    new_totp_secret,
    normalize_username,
    totp_uri,
)
from extensions import db
from models import AdminUser


def _prompt_password():
    while True:
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        if len(password) >= MIN_PASSWORD_LENGTH:
            return password
        click.echo(f"Use at least {MIN_PASSWORD_LENGTH} characters.")


def _show_qr(uri):
    try:
        import qrcode
    except ImportError:
        return
    qr = qrcode.QRCode(border=1)
    qr.add_data(uri)
    qr.print_ascii(invert=True)


def _enroll_authenticator(username):
    """Show a new secret as a QR code and require one valid code before saving it."""
    secret = new_totp_secret()
    uri = totp_uri(username, secret, current_app.config.get("BUSINESS_NAME", "Admin"))
    click.echo("\nScan this QR code with an authenticator app")
    click.echo("(Google Authenticator, Microsoft Authenticator, Authy, 1Password):\n")
    _show_qr(uri)
    click.echo(f"\nCan't scan it? Enter this key manually: {secret}\n")
    for _ in range(3):
        code = click.prompt("Enter the 6-digit code the app shows")
        if code_matches(secret, code):
            return secret
        click.echo("That code didn't match. Check the phone's clock is set automatically and try again.")
    raise click.ClickException("Authenticator setup failed; nothing was saved.")


def _ensure_schema():
    # CLI commands don't trigger the first-request auto-migrate, so apply
    # pending migrations here (e.g. a fresh database without admin_users).
    if current_app.config.get("AUTO_MIGRATE"):
        from schema import upgrade_database

        upgrade_database()


def register_admin_cli(app):
    @app.cli.command("create-admin")
    @click.argument("username")
    def create_admin(username):
        """Create an owner-dashboard login."""
        _ensure_schema()
        username = normalize_username(username)
        if not username:
            raise click.ClickException("Username can't be blank.")
        if AdminUser.query.filter_by(username=username).first():
            raise click.ClickException(f"'{username}' already exists. Use reset-admin to change it.")
        password = _prompt_password()
        secret = _enroll_authenticator(username)
        db.session.add(AdminUser(username=username, password_hash=hash_password(password), totp_secret=secret))
        db.session.commit()
        click.echo(f"Created '{username}'. Sign in at /admin/login.")

    @app.cli.command("reset-admin")
    @click.argument("username")
    def reset_admin(username):
        """Set a new password and authenticator for a login, and sign out its sessions."""
        _ensure_schema()
        user = AdminUser.query.filter_by(username=normalize_username(username)).first()
        if user is None:
            raise click.ClickException(f"No login named '{username}'.")
        password = _prompt_password()
        secret = _enroll_authenticator(user.username)
        user.password_hash = hash_password(password)
        user.totp_secret = secret
        user.last_totp_step = None
        user.failed_logins = 0
        user.locked_until = None
        user.session_version += 1
        db.session.commit()
        click.echo(f"Reset '{user.username}'. Existing sessions are signed out.")

    @app.cli.command("delete-admin")
    @click.argument("username")
    def delete_admin(username):
        """Delete an owner-dashboard login."""
        _ensure_schema()
        user = AdminUser.query.filter_by(username=normalize_username(username)).first()
        if user is None:
            raise click.ClickException(f"No login named '{username}'.")
        click.confirm(f"Delete '{user.username}'?", abort=True)
        db.session.delete(user)
        db.session.commit()
        click.echo(f"Deleted '{user.username}'.")

    @app.cli.command("list-admins")
    def list_admins():
        """List owner-dashboard logins."""
        _ensure_schema()
        users = AdminUser.query.order_by(AdminUser.username).all()
        if not users:
            click.echo("No admin logins. Create one with: flask --app app create-admin <username>")
        for user in users:
            last = user.last_login_at.isoformat(timespec="minutes") if user.last_login_at else "never"
            click.echo(f"{user.username}  (last sign-in: {last})")
