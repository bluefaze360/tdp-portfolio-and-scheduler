import os
from flask import Flask, jsonify, render_template, request
import psycopg

app = Flask(__name__)

# Placeholder portfolio content. Real project photos/descriptions from the
# business owner should replace these entries.
PORTFOLIO_PROJECTS = [
    {
        "title": "Modern Living Room Refresh",
        "category": "Interior Painting",
        "description": "Warm neutral repaint of an open-concept living and dining area.",
        "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Craftsman Exterior Repaint",
        "category": "Exterior Painting",
        "description": "Full exterior repaint including trim and siding on a two-story home.",
        "image": "https://images.unsplash.com/photo-1523217582562-09d0def993a6?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Kitchen Cabinet Refinish",
        "category": "Cabinet Refinishing",
        "description": "Sprayed and refinished kitchen cabinetry in a satin white finish.",
        "image": "https://images.unsplash.com/photo-1556911220-e15b29be8c8f?auto=format&fit=crop&w=800&q=80",
    },
    {
        "title": "Backyard Deck Staining",
        "category": "Deck and Fence Staining",
        "description": "Cleaned, sanded, and stained a cedar deck for weather protection.",
        "image": "https://images.unsplash.com/photo-1591825729269-caeb344f6df2?auto=format&fit=crop&w=800&q=80",
    },
]


def get_db_connection():
    database_url = os.getenv(
        "DATABASE_URL",
        "dbname=painting_contractor user=postgres host=localhost port=5432",
    )
    return psycopg.connect(database_url)


def init_db():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS leads (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT,
                    project_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS appointments (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT,
                    project_type TEXT NOT NULL,
                    appointment_date DATE NOT NULL,
                    appointment_time TEXT NOT NULL,
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT NOW(),
                    UNIQUE (appointment_date, appointment_time)
                )
                """
            )
        conn.commit()


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/portfolio")
def portfolio():
    return render_template("portfolio.html")


@app.route("/schedule")
def schedule_page():
    return render_template("schedule.html")


@app.route("/api/portfolio")
def portfolio_projects():
    return jsonify(PORTFOLIO_PROJECTS)


@app.route("/api/schedule", methods=["GET"])
def schedule_availability():
    date = request.args.get("date", "").strip()
    if not date:
        return jsonify({"error": "date query parameter is required"}), 400

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT appointment_time FROM appointments WHERE appointment_date = %s",
                (date,),
            )
            booked = [row[0] for row in cur.fetchall()]

    return jsonify({"date": date, "booked_times": booked})


@app.route("/api/schedule", methods=["POST"])
def create_appointment():
    payload = request.get_json(silent=True) or {}
    required_fields = ["name", "email", "project_type", "date", "time"]

    missing = [
        field
        for field in required_fields
        if not isinstance(payload.get(field), str) or not payload.get(field).strip()
    ]
    if missing:
        return (
            jsonify(
                {
                    "error": "Missing required fields",
                    "missing": missing,
                }
            ),
            400,
        )

    date = payload["date"].strip()
    time = payload["time"].strip()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM appointments WHERE appointment_date = %s AND appointment_time = %s",
                (date, time),
            )
            if cur.fetchone():
                return (
                    jsonify({"error": "That time slot is already booked. Please choose another."}),
                    409,
                )

            cur.execute(
                """
                INSERT INTO appointments (name, email, phone, project_type, appointment_date, appointment_time, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    payload["name"].strip(),
                    payload["email"].strip(),
                    payload.get("phone", "").strip() or None,
                    payload["project_type"].strip(),
                    date,
                    time,
                    payload.get("notes", "").strip() or None,
                ),
            )
        conn.commit()

    return jsonify({"message": "Appointment request received! We'll confirm shortly."}), 201


@app.route("/api/contact", methods=["POST"])
def contact():
    payload = request.get_json(silent=True) or {}
    required_fields = ["name", "email", "project_type", "message"]

    missing = [
        field
        for field in required_fields
        if not isinstance(payload.get(field), str) or not payload.get(field).strip()
    ]
    if missing:
        return (
            jsonify(
                {
                    "error": "Missing required fields",
                    "missing": missing,
                }
            ),
            400,
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO leads (name, email, phone, project_type, message)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    payload["name"].strip(),
                    payload["email"].strip(),
                    payload.get("phone", "").strip() or None,
                    payload["project_type"].strip(),
                    payload["message"].strip(),
                ),
            )
        conn.commit()

    return jsonify({"message": "Thanks! We will contact you soon."}), 201


@app.route("/api/services")
def services():
    return jsonify(
        [
            "Interior Painting",
            "Exterior Painting",
            "Cabinet Refinishing",
            "Drywall Repair",
            "Deck and Fence Staining",
        ]
    )


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000)
