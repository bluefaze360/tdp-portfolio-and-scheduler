# tdp-temp

Small painting contractor website with:
- Frontend: HTML/CSS/JavaScript
- Backend: Python (Flask, Flask-SQLAlchemy)
- Database: PostgreSQL, schema managed with Flask-Migrate (Alembic)

Pages: home (`/`), portfolio (`/portfolio`), and appointment scheduling (`/schedule`).

## Origin note

This project recreates the shape of an earlier "Web-based Project Portfolio
and Scheduler" site (originally built as a CSSE capstone, presented under the
name "Duck Painting") after that codebase was no longer available — only a
presentation poster survived. The current branding ("Brush & Beam Painting"),
contact details, and portfolio photos are all placeholders and intentionally
left untouched for now; swap them for the real business's info/photos when
available.

## Run locally

1. Create a PostgreSQL database named `painting_contractor`.
2. Set `DATABASE_URL` (optional; this is the default):
   `postgresql://postgres@localhost:5432/painting_contractor`
   The older keyword form (`dbname=painting_contractor user=postgres host=localhost port=5432`) also works.
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Start the app any of these ways:
   ```bash
   python app.py
   flask --app app run
   gunicorn "app:create_app()"
   ```
5. Open `http://localhost:5000`

Pending migrations run automatically before the first request each process
serves (guarded by a Postgres advisory lock so multiple workers don't race).
Set `AUTO_MIGRATE=0` to turn that off and run `flask --app app db upgrade` as
a deploy step instead. A database created by the old `init_db()` is detected
and stamped at the baseline revision, so existing leads are kept.

## Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection |
| `AUTO_MIGRATE` | `1` (default) runs migrations on first request; `0` disables |
| `ADMIN_API_TOKEN` | Bearer token for the staff-only appointment endpoints. Unset = those endpoints return 503 |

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

## API

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/services` | – | Services list (`catalog.py`, also used by the form) |
| POST | `/api/contact` | – | Create a lead |
| POST | `/api/appointments` | – | Request an appointment; queues email (and SMS if a phone is given) |
| GET | `/api/appointments?status=` | admin | List appointments |
| GET | `/api/appointments/<id>` | admin | Get one appointment |
| PATCH | `/api/appointments/<id>` | admin | `{"status": "confirmed"\|"cancelled"}`; queues a notification |

`requested_start` must be an ISO 8601 datetime with a timezone offset, in the future.

## Stubs

- `notifications.get_sender()` returns no provider, so queued notifications
  stay `pending`. `flask --app app dispatch-notifications` will send them once
  a provider (e.g. Twilio) implements `NotificationSender`.
- `geocoding.geocode()` returns `None`; it will call the Google Geocoding API
  and store lat/lng for the Maps Embed view.

## Tests

Tests use in-memory SQLite, so no Postgres server is needed:
```bash
python -m unittest discover -s tests -v
```
