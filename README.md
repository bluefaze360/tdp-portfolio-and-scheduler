# tdp-temp

Small painting contractor website with:
- Frontend: HTML/CSS/JavaScript
- Backend: Python (Flask)
- Database: PostgreSQL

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
2. Set `DATABASE_URL` (example):
   `dbname=painting_contractor user=postgres host=localhost port=5432`
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Start the app:
   ```bash
   python app.py
   ```
5. Open `http://localhost:5000`

## Tests

Run backend tests:
```bash
python -m unittest discover -s tests -v
```
