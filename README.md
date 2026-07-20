# tdp-temp

Small painting contractor website with:
- Frontend: HTML/CSS/JavaScript
- Backend: Python (Flask)
- Database: PostgreSQL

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
