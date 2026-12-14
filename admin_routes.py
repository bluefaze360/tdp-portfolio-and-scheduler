"""Owner dashboard pages: /admin/login, /admin/logout, /admin.

The dashboard itself is a static page; admin.js loads and changes
appointments through the /api/appointments endpoints, which accept the
signed-in session (see admin_auth.require_admin).
"""

from flask import Blueprint, current_app, redirect, render_template, request, url_for

from admin_auth import (
    LoginError,
    admin_enabled,
    authenticate,
    csrf_token,
    csrf_valid,
    current_admin,
    log_in,
    log_out,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# Admin pages load only their own scripts/styles; Google Maps iframes are
# allowed for the job-site map.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "frame-src https://www.google.com; "
    "frame-ancestors 'none'; "
    "form-action 'self'; "
    "base-uri 'none'; "
    "object-src 'none'"
)


@admin_bp.after_request
def admin_security_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    return response


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if not admin_enabled():
        return render_template("admin_login.html", disabled=True), 503
    if current_admin() is not None:
        return redirect(url_for("admin.dashboard"))

    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "")
        try:
            user = authenticate(username, request.form.get("password"), request.form.get("code"))
        except LoginError as exc:
            error = str(exc)
        else:
            log_in(user)
            return redirect(url_for("admin.dashboard"))

    status = 401 if error else 200
    return render_template("admin_login.html", error=error, username=username), status


@admin_bp.route("/logout", methods=["POST"])
def logout():
    if current_admin() is not None and csrf_valid(request.form.get("csrf_token")):
        log_out()
    return redirect(url_for("admin.login"))


@admin_bp.route("")
@admin_bp.route("/")
def dashboard():
    user = current_admin()
    if user is None:
        return redirect(url_for("admin.login"))
    return render_template(
        "admin.html",
        username=user.username,
        csrf_token=csrf_token(),
        business_timezone=current_app.config["BUSINESS_TIMEZONE"],
        maps_embed_key=current_app.config.get("GOOGLE_MAPS_EMBED_API_KEY") or "",
    )
