# Resolvo IT Help Desk

Resolvo is a beginner-friendly full-stack IT support application built with Flask and SQLite. Requesters can submit and track tickets without logging in. Administrators and technicians use separate staff accounts.

## Folder Overview

- `app.py` contains the Flask routes and application setup.
- `schema.sql` creates the users, tickets, and ticket notes tables.
- `templates/` contains Jinja HTML pages.
- `static/css/style.css` controls the layout and responsive design.
- `static/js/main.js` provides the mobile hamburger menu.
- `database.py` is kept as a database helper for existing local setup; the app uses SQLite directly in `app.py`.
- `requirements.txt` lists the Python packages.
- `Procfile` tells Render how to start the Gunicorn web server.

## Status Flow

Open -> Assigned -> In Progress -> Resolved -> Closed

## Initial Administrator Setup

On a new database, set `RESOLVO_ADMIN_PASSWORD` securely before starting the app. `app.py` creates the initial administrator account using that environment variable. Existing administrator accounts and passwords are not changed.

Do not commit the password, `SECRET_KEY`, or `.env` files.

## Run Locally on Windows

1. Open a terminal in the project folder.
2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install packages:
   ```powershell
   pip install -r requirements.txt
   ```
4. Set a local secret key:
   ```powershell
   $env:SECRET_KEY="replace-with-a-long-random-secret"
   ```
5. Start the app:
   ```powershell
   python app.py
   ```
6. Open `http://127.0.0.1:5000` in a browser.

For production-style local testing, run:

```powershell
$env:SECRET_KEY="replace-with-a-long-random-secret"
gunicorn app:app
```

The SQLite database is stored in `instance/resolvo.db`. Do not delete it while the app is running.

## Deploy Free on Render

1. Create a GitHub repository and push this project.
2. Sign in to Render and select **New > Web Service**.
3. Connect the GitHub repository.
4. Use `Python 3` as the runtime.
5. Set the build command to `pip install -r requirements.txt`.
6. Set the start command to `gunicorn app:app`.
7. Add an environment variable named `SECRET_KEY` with a long random value.
8. Click **Deploy**.

SQLite works for a small demonstration but Render's local disk is not permanent. For a reliable permanent deployment, use persistent disk or replace SQLite with a hosted database. Do not commit `.env` or your real secret key.

## Daily Use

- Requesters submit requests on **Submit Request** and track their tickets with both the ticket reference and registered requester email.
- Administrators can assign technicians, change priority, manage staff accounts, and filter tickets.
- Technicians can update statuses, add progress notes, and record resolutions only for their assigned tickets.
