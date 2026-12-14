# tdp-temp

Small painting contractor website with:
- Frontend: HTML/CSS/JavaScript
- Backend: Python (Flask, Flask-SQLAlchemy)
- Database: PostgreSQL, schema managed with Flask-Migrate (Alembic)

Pages: home (`/`), portfolio (`/portfolio`), and appointment scheduling (`/schedule`).

<!-- ## Origin note

This project recreates the shape of an earlier "Web-based Project Portfolio
and Scheduler" site (originally built as a CSSE capstone, presented under the
name "Duck Painting") after that codebase was no longer available — only a
presentation poster survived. The current branding ("Brush & Beam Painting"),
contact details, and portfolio photos are all placeholders and intentionally
left untouched for now; swap them for the real business's info/photos when
available. -->

## Run locally

The site is served by Flask; there is no separate frontend build or npm install.
You need Python, pip, and a running PostgreSQL server.

1. With PostgreSQL running, create a database named `painting_contractor`
   (for example, `createdb -U postgres painting_contractor`). The default
   connection uses the local `postgres` role. If your PostgreSQL setup uses
   different credentials, set `DATABASE_URL` before starting the app, for
   example:
   ```bash
   export DATABASE_URL="postgresql+psycopg://db-user@localhost:5432/painting_contractor"
   ```
2. Create and activate a virtual environment, then install the Python packages:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```
3. Start the development server:
   ```bash
   python app.py
   ```
   Or use Flask's development server:
   ```bash
   flask --app app run --debug
   ```
4. Open <http://localhost:5000>.

The first request automatically applies pending migrations (`AUTO_MIGRATE=1`
by default). For deployments that manage migrations separately, set
`AUTO_MIGRATE=0` and run `flask --app app db upgrade` before starting the
server. Automatic migrations use a Postgres advisory lock to prevent multiple
workers from migrating at the same time. A database created by the old
`init_db()` is detected and stamped at the baseline revision so existing leads
are kept.

`python app.py` binds to `0.0.0.0:5000`; `flask --app app run` binds to
`127.0.0.1:5000` by default. Gunicorn is not included in `requirements.txt`;
install it separately if you want to run the app with Gunicorn.

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection. Defaults to `postgresql+psycopg://postgres@localhost:5432/painting_contractor`. Also accepts `postgres://`, `postgresql://`, and libpq keyword connection strings. |
| `AUTO_MIGRATE` | `1` (default) runs migrations on first request; `0` disables |
| `ADMIN_API_TOKEN` | Bearer token for scripts calling the admin appointment endpoints. Unset = token requests return 503 (the dashboard session still works) |
| `SECRET_KEY` | Signs the owner-dashboard session cookie. Long random string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Unset = dashboard disabled |
| `SESSION_COOKIE_SECURE` | `1` (default) sends the session cookie over HTTPS only. Set `0` for local development over plain http |
| `SMTP_HOST` | SMTP server for email notifications (e.g. `smtp.gmail.com`). Unset = email stays `pending` |
| `SMTP_PORT` | `587` (default, STARTTLS) or `465` (implicit TLS) |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | SMTP login. For Gmail, use an app password (needs 2-Step Verification) |
| `EMAIL_FROM` | From address. Defaults to `SMTP_USERNAME` |
| `OWNER_EMAIL` | Gets an email for each new contact-form lead (Reply-To is the lead). Unset = no lead alerts |
| `BUSINESS_NAME` | Name used in emails. Default `The Duck Painting` |
| `BUSINESS_TIMEZONE` | Time zone appointment times are shown in. Default `America/Los_Angeles` |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Path to the Google service account JSON key (on Render, a Secret File: `/etc/secrets/<name>.json`). Never commit it |
| `GOOGLE_CALENDAR_ID` | Calendar to put confirmed appointments on (Google Calendar > Settings > Integrate calendar). Unset either = no calendar sync |
| `GOOGLE_GEOCODING_API_KEY` | Server-only key for the Geocoding API: turns a booking's address into a map pin, once, on submit. Unset = no pins |
| `GOOGLE_MAPS_EMBED_API_KEY` | Key for the Maps Embed API (free), used by the map on each dashboard card. Visible in the page, so restrict it to your site's address. Unset = no maps |
| `GEOCODING_REGION` | Country bias for geocoding results (default `us`) |
| `APPOINTMENT_DURATION_MINUTES` | Length of calendar events. Default `60` |
| `NOTIFICATION_DISPATCH_INTERVAL` | Seconds between background passes that send pending notifications and retry calendar syncs. Default `30`; `0` = off |

## Database migrations

```bash
flask --app app db upgrade              # apply all migrations
flask --app app db downgrade            # roll back one
flask --app app db history              # list revisions
flask --app app db migrate -m "message" # autogenerate a new one after changing models.py
```

| Revision | Change |
|---|---|
| `0001_baseline_leads` | `leads` table (as the original `init_db()` created it) |
| `0002_appointments` | `appointments` table: client info, requested start, status, optional lead link |
| `0003_notifications` | `notifications` table: outbound SMS/email queue and log |
| `0004_appointment_location` | `address`, `latitude`, `longitude`, `geocoded_at` on `appointments` |
| `0005_appointment_calendar_event` | `google_event_id` on `appointments` |
| `0006_admin_users` | `admin_users` table for owner-dashboard logins |
| `0007_leads_created_at_tz` | `leads.created_at` stores a time zone, like the other tables |
| `0008_appointment_geocode_quality` | `geocoded_address` and `geocode_approximate` on `appointments` |

## API

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/services` | – | Services list (`catalog.py`, also used by the form) |
| POST | `/api/contact` | – | Create a lead; queues an email to `OWNER_EMAIL` if set |
| GET | `/api/leads` | admin | List leads, newest first |
| POST | `/api/appointments` | – | Request an appointment; queues email (and SMS if a phone is given) |
| GET | `/api/appointments?status=` | admin | List appointments |
| GET | `/api/appointments/<id>` | admin | Get one appointment |
| PATCH | `/api/appointments/<id>` | admin | `{"status": "confirmed"\|"cancelled"}`; queues a notification and creates/deletes the Google Calendar event |
| DELETE | `/api/appointments/<id>` | admin | Permanently delete (e.g. test bookings). No email; removes its notifications and calendar event |

`requested_start` must be an ISO 8601 datetime with a timezone offset, in the future.

## Owner dashboard

`/admin` is where the owner confirms, cancels, and deletes appointments. It isn't linked from the public site.

Sign-in takes a username, password, and a 6-digit code from an authenticator app
(Google Authenticator, Microsoft Authenticator, Authy, 1Password). There's no sign-up page;
logins are managed from the command line:

```bash
flask --app app create-admin <username>   # prompts for a password, shows a QR code to scan
flask --app app reset-admin <username>    # new password + authenticator; signs out its sessions
flask --app app delete-admin <username>
flask --app app list-admins
```

To manage production logins, run these locally with `DATABASE_URL` set to the production
database's external connection string. Requires `SECRET_KEY` on the server.

Protections: hashed passwords, single-use codes, a 15-minute lock after 5 failed attempts,
8-hour sessions (HttpOnly, SameSite=Lax, Secure cookies), CSRF tokens on every change, and
no-index / no-cache / no-framing headers on admin pages. "admin" in the API table means a
signed-in dashboard session *or* `Authorization: Bearer <ADMIN_API_TOKEN>`.

## Job-site maps

When an appointment with an address is booked, `geocoding.py` looks it up once with the Google
Geocoding API and stores the latitude/longitude. The owner dashboard shows a map with a pin on
each appointment's card using the Maps Embed API, which is free and doesn't geocode again. If
geocoding fails, the booking still goes through; the card just shows no map.

Use two keys from the same Google Cloud project:

1. **Geocoding key** (`GOOGLE_GEOCODING_API_KEY`): API restriction = Geocoding API only. It
   never leaves the server.
2. **Embed key** (`GOOGLE_MAPS_EMBED_API_KEY`): API restriction = Maps Embed API only, and
   application restriction = Websites, listing `https://<your-site>.onrender.com/*` (and
   `http://localhost:5000/*` for local testing).

The Geocoding API needs a billing account on the project; usage at this scale stays inside
Google's monthly free allowance. To add pins to appointments booked before the key was set:

```bash
flask --app app geocode-appointments
```

Add `--all` to re-check every appointment, e.g. after this feature was added.

The address is one free-text field; Google parses it, so no fixed format is required. The
dashboard shows Google's cleaned-up version of the address when it differs from what the
customer typed, and marks a pin **Approximate location** when Google matched only part of the
address or could only place it at the center of a street, ZIP code, or city. Addresses are
limited to 300 characters.

## Google Calendar sync

One-way: confirming an appointment creates an event on the business calendar,
cancelling deletes it. The app never reads the calendar, so events added by
hand do not block booking times.

Setup:
1. In Google Cloud, enable the **Google Calendar API** and create a
   **service account**; download its JSON key.
2. Share the business calendar with the service account's email address,
   with **Make changes to events** permission.
3. Set `GOOGLE_SERVICE_ACCOUNT_FILE` and `GOOGLE_CALENDAR_ID`.

A Calendar error never blocks the status change. It is logged and retried by
the background pass, or on demand with `flask --app app sync-calendar`.

## Stubs

- Email notifications (requested / confirmed / cancelled) are sent over SMTP
  by `email_sender.py` once `SMTP_HOST` is set. They go out from a background
  thread every `NOTIFICATION_DISPATCH_INTERVAL` seconds, or on demand with
  `flask --app app dispatch-notifications`. A send that errors is marked
  `failed` with the error text and is not retried automatically.
  Render's free tier blocks outbound SMTP ports, so this needs a paid instance.
- SMS is still stubbed: SMS notifications are queued but stay `pending` until
  a Twilio sender implements `NotificationSender` in `notifications.get_sender()`.

## Tests

Tests use in-memory SQLite, so no Postgres server is needed:
```bash
python -m unittest discover -s tests -v
```
