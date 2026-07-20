import os
from flask import Flask, jsonify, render_template, request
import psycopg

app = Flask(__name__)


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
        conn.commit()


@app.route("/")
def home():
    return render_template("index.html")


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
