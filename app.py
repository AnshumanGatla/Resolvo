import os
import re
import secrets
import sqlite3
import time
from functools import wraps
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "instance" / "resolvo.db"

app = Flask(__name__)
production_mode = os.environ.get("FLASK_ENV", "").lower() == "production" or os.environ.get("RENDER", "") == "true"
secret_key = os.environ.get("SECRET_KEY", "").strip()
if production_mode and not secret_key:
    raise RuntimeError("SECRET_KEY must be configured in production.")
if not secret_key:
    secret_key = secrets.token_hex(32)

app.config["SECRET_KEY"] = secret_key
app.config["DATABASE"] = DATABASE
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SECURE"] = production_mode
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


def get_db():
    """Open a database connection with a row-shaped result format."""
    connection = sqlite3.connect(app.config["DATABASE"], timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def is_valid_email(email):
    """Check that a requester email has a complete address format."""
    pattern = r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
    return bool(re.fullmatch(pattern, email))


def init_db():
    """Create tables and safely migrate existing staff accounts to Staff IDs."""
    app.config["DATABASE"].parent.mkdir(parents=True, exist_ok=True)
    connection = get_db()
    connection.executescript((BASE_DIR / "schema.sql").read_text(encoding="utf-8"))

    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
    needs_staff_migration = "staff_id" not in columns
    if "staff_id" in columns:
        needs_staff_migration = connection.execute("SELECT COUNT(*) FROM users WHERE staff_id IS NULL OR trim(staff_id) = ''").fetchone()[0] > 0
    if needs_staff_migration:
        if "staff_id" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN staff_id TEXT")
        users = connection.execute("SELECT id, role FROM users ORDER BY id").fetchall()
        technician_number = 1
        admin_number = 1
        for user in users:
            if user["role"] == "admin":
                staff_id = f"ADMIN{admin_number:02d}"
                admin_number += 1
            else:
                staff_id = f"TECH{technician_number:03d}"
                technician_number += 1
            connection.execute("UPDATE users SET staff_id = ? WHERE id = ?", (staff_id, user["id"]))

        connection.commit()
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("""
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                staff_id TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'technician'))
            )
        """)
        connection.execute("""
            INSERT INTO users_new (id, name, staff_id, password_hash, role)
            SELECT id, name, staff_id, password_hash, role FROM users
        """)
        connection.execute("DROP TABLE users")
        connection.execute("ALTER TABLE users_new RENAME TO users")
        connection.execute("PRAGMA foreign_keys = ON")

    admin = connection.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
    if admin is None:
        staff_password = os.environ.get("RESOLVO_ADMIN_PASSWORD", "").strip()
        if not staff_password:
            connection.close()
            raise RuntimeError("Set RESOLVO_ADMIN_PASSWORD before creating the first administrator.")
        connection.execute(
            "INSERT INTO users (name, staff_id, password_hash, role) VALUES (?, ?, ?, ?)",
            ("System Administrator", "ADMIN01", generate_password_hash(staff_password), "admin"),
        )
    connection.commit()
    connection.close()


def login_required(role=None):
    """Restrict a route to logged-in staff with an optional role."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to continue.", "error")
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("You do not have permission to view that page.", "error")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def ticket_status_class(status):
    """Return a CSS class matching a ticket status."""
    return status.lower().replace(" ", "-")


app.jinja_env.globals["status_class"] = ticket_status_class


@app.route("/")
def home():
    """Display the public help desk welcome page."""
    return render_template("home.html", active_page="home")


@app.route("/submit", methods=["GET", "POST"])
def submit_request():
    """Receive and save a public service request or incident."""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        department = request.form.get("department", "").strip()
        category = request.form.get("category", "").strip()
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        priority = request.form.get("priority", "Medium").strip()

        if not all([name, email, department, category, title, description]):
            flash("Please complete all required fields.", "error")
            return render_template("submit.html", active_page="submit", form=request.form)
        email = email.strip()
        if not is_valid_email(email):
            flash("Enter a valid requester email address, such as ram@gmail.com.", "error")
            return render_template("submit.html", active_page="submit", form=request.form)

        connection = get_db()
        try:
            cursor = connection.execute(
                """INSERT INTO tickets
                (reference, requester_name, requester_email, department, category, title,
                 description, priority, status)
                VALUES ('', ?, ?, ?, ?, ?, ?, ?, 'Open')""",
                (name, email, department, category, title, description, priority),
            )
            reference = f"RES-{cursor.lastrowid:04d}"
            connection.execute("UPDATE tickets SET reference = ? WHERE id = ?", (reference, cursor.lastrowid))
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            flash("The ticket could not be created. Please try again.", "error")
            return render_template("submit.html", active_page="submit", form=request.form)
        finally:
            connection.close()

        flash(f"Your ticket was submitted successfully. Reference: {reference}", "success")
        return redirect(url_for("track_ticket", reference=reference))

    return render_template("submit.html", active_page="submit", form={})


@app.route("/track", methods=["GET", "POST"])
def track_ticket():
    """Look up a ticket only with both its reference and requester email."""
    if request.method == "POST":
        reference = request.form.get("reference", "").strip().upper()
        requester_email = request.form.get("requester_email", "").strip().lower()
    else:
        reference = request.args.get("reference", "").strip().upper()
        requester_email = request.args.get("requester_email", "").strip().lower()

    ticket = None
    notes = []

    should_search = request.method == "POST" or bool(reference and requester_email)

    if should_search:
        if not reference or not requester_email:
            if request.method == "POST":
                flash("Enter both the ticket reference and requester email.", "error")
        elif not is_valid_email(requester_email):
            flash("No ticket matches that reference and requester email.", "error")
            record_failed_attempt("track", 900)
        elif tracking_is_limited():
            flash("Too many tracking attempts. Please try again after 15 minutes.", "error")
        else:
            connection = get_db()
            ticket = connection.execute(
                "SELECT * FROM tickets WHERE upper(reference) = ? AND lower(requester_email) = ?",
                (reference, requester_email),
            ).fetchone()
            if ticket:
                notes = connection.execute(
                    "SELECT * FROM ticket_notes WHERE ticket_id = ? ORDER BY created_at DESC", (ticket["id"],)
                ).fetchall()
                clear_failed_attempts("track")
            else:
                flash("No ticket matches that reference and requester email.", "error")
                record_failed_attempt("track", 900)
            connection.close()

    return render_template(
        "track.html",
        active_page="track",
        reference=reference,
        requester_email=requester_email,
        ticket=ticket,
        notes=notes,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an administrator or technician."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        staff_id = request.form.get("staff_id", "").strip().upper()
        password = request.form.get("password", "")

        if not staff_id:
            flash("Incorrect Staff ID or password.", "error")
            return render_template("login.html", active_page="login")

        attempt_status = get_attempt_status("login_account", staff_id)
        if attempt_status and attempt_status[0] >= 5:
            lock_remaining = start_account_lockout(staff_id)
            flash("Login temporarily locked. Try again in " + format_lockout_time(lock_remaining) + ".", "error")
            return render_template("login.html", active_page="login")

        lock_remaining = login_lock_remaining(staff_id)
        if lock_remaining:
            flash("Login temporarily locked. Try again in " + format_lockout_time(lock_remaining) + ".", "error")
            return render_template("login.html", active_page="login")

        connection = get_db()
        user = connection.execute("SELECT * FROM users WHERE upper(staff_id) = ?", (staff_id,)).fetchone()
        connection.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            session["staff_id"] = user["staff_id"]
            clear_failed_logins(staff_id)
            flash("Login successful. Welcome back!", "success")
            if user["role"] == "admin":
                return redirect(url_for("dashboard"))
            return redirect(url_for("my_tickets"))

        flash("Incorrect Staff ID or password.", "error")
        record_failed_login(staff_id)
        remaining_attempts = get_remaining_login_attempts(staff_id)
        flash("Incorrect Staff ID or password. " + str(remaining_attempts) + " attempt" + ("s" if remaining_attempts != 1 else "") + " remaining.", "error")

    return render_template("login.html", active_page="login")


@app.route("/logout", methods=["POST"])
def logout():
    """End the current staff session after a confirmed POST."""
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required()
def dashboard():
    """Route staff to the appropriate dashboard or show admin overview."""
    if session["role"] == "technician":
        return redirect(url_for("my_tickets"))

    connection = get_db()
    tickets = connection.execute("SELECT * FROM tickets ORDER BY created_at DESC").fetchall()
    technicians = connection.execute("SELECT * FROM users WHERE role = 'technician'").fetchall()
    counts = {
        "Open": sum(ticket["status"] == "Open" for ticket in tickets),
        "Assigned": sum(ticket["status"] == "Assigned" for ticket in tickets),
        "In Progress": sum(ticket["status"] == "In Progress" for ticket in tickets),
        "Resolved": sum(ticket["status"] == "Resolved" for ticket in tickets),
        "Closed": sum(ticket["status"] == "Closed" for ticket in tickets),
    }
    connection.close()
    return render_template("admin/dashboard.html", active_page="dashboard", tickets=tickets, technicians=technicians, counts=counts)


@app.route("/admin/tickets")
@login_required("admin")
def all_tickets():
    """Show every ticket and optionally filter by status."""
    status = request.args.get("status", "All")
    connection = get_db()
    technicians = connection.execute("SELECT * FROM users WHERE role = 'technician' ORDER BY name").fetchall()
    if status == "All":
        tickets = connection.execute("SELECT * FROM tickets ORDER BY created_at DESC").fetchall()
    else:
        tickets = connection.execute("SELECT * FROM tickets WHERE status = ? ORDER BY created_at DESC", (status,)).fetchall()
    connection.close()
    statuses = ["All", "Open", "Assigned", "In Progress", "Resolved", "Closed"]
    return render_template("admin/tickets.html", active_page="tickets", tickets=tickets, technicians=technicians, statuses=statuses, status=status)


@app.route("/admin/tickets/<int:ticket_id>", methods=["POST"])
@login_required("admin")
def update_ticket(ticket_id):
    """Update a ticket priority or assigned technician."""
    priority = request.form.get("priority")
    assigned_to = request.form.get("assigned_to")
    connection = get_db()

    if priority:
        connection.execute("UPDATE tickets SET priority = ? WHERE id = ?", (priority, ticket_id))
    if assigned_to:
        connection.execute("UPDATE tickets SET assigned_to = ?, status = 'Assigned' WHERE id = ?", (int(assigned_to), ticket_id))
    elif "assigned_to" in request.form:
        connection.execute("UPDATE tickets SET assigned_to = NULL, status = 'Open' WHERE id = ?", (ticket_id,))

    connection.commit()
    connection.close()
    flash("Ticket details updated.", "success")
    return redirect(request.referrer or url_for("all_tickets"))


@app.route("/admin/technicians", methods=["GET", "POST"])
@login_required("admin")
def technicians():
    """List technicians and add or remove technician accounts."""
    connection = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            name = request.form.get("name", "").strip()
            staff_id = request.form.get("staff_id", "").strip().upper()
            password = request.form.get("password", "")
            if not name or not staff_id or not password:
                flash("Name, Staff ID, and temporary password are required.", "error")
            else:
                try:
                    connection.execute(
                        "INSERT INTO users (name, staff_id, password_hash, role) VALUES (?, ?, ?, 'technician')",
                        (name, staff_id, generate_password_hash(password)),
                    )
                    connection.commit()
                    flash("Technician account added.", "success")
                except sqlite3.IntegrityError:
                    flash("A technician with that Staff ID already exists.", "error")
        elif action == "remove":
            technician_id = int(request.form.get("technician_id", 0))
            if technician_id == session["user_id"]:
                flash("This account cannot be removed.", "error")
            else:
                in_use = connection.execute("SELECT id FROM tickets WHERE assigned_to = ? LIMIT 1", (technician_id,)).fetchone()
                if in_use:
                    flash("Unassign this technician from tickets before removing the account.", "error")
                else:
                    connection.execute("DELETE FROM users WHERE id = ? AND role = 'technician'", (technician_id,))
                    connection.commit()
                    flash("Technician account removed.", "success")

    technician_list = connection.execute("SELECT * FROM users WHERE role = 'technician' ORDER BY name").fetchall()
    connection.close()
    return render_template("admin/technicians.html", active_page="technicians", technicians=technician_list)


@app.route("/technician/tickets")
@login_required("technician")
def my_tickets():
    """Show only tickets assigned to the logged-in technician."""
    connection = get_db()
    tickets = connection.execute(
        "SELECT * FROM tickets WHERE assigned_to = ? ORDER BY created_at DESC", (session["user_id"],)
    ).fetchall()
    connection.close()
    return render_template("technician/tickets.html", active_page="my_tickets", tickets=tickets)


@app.route("/technician/tickets/<int:ticket_id>", methods=["GET", "POST"])
@login_required("technician")
def technician_ticket(ticket_id):
    """Allow a technician to update status, add notes, and record resolution."""
    connection = get_db()
    ticket = connection.execute(
        "SELECT * FROM tickets WHERE id = ? AND assigned_to = ?", (ticket_id, session["user_id"])
    ).fetchone()
    if ticket is None:
        connection.close()
        flash("That ticket is not assigned to you.", "error")
        return redirect(url_for("my_tickets"))

    if request.method == "POST":
        status = request.form.get("status")
        note = request.form.get("note", "").strip()
        resolution = request.form.get("resolution", "").strip()

        if status not in ["Assigned", "In Progress", "Resolved", "Closed"]:
            flash("Please choose a valid status.", "error")
        else:
            connection.execute("UPDATE tickets SET status = ?, resolution = ? WHERE id = ?", (status, resolution or None, ticket_id))
            if note:
                connection.execute(
                    "INSERT INTO ticket_notes (ticket_id, author, note) VALUES (?, ?, ?)",
                    (ticket_id, session["name"], note),
                )
            connection.commit()
            flash("Ticket updated successfully.", "success")
            ticket = connection.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()

    notes = connection.execute(
        """SELECT author, note, created_at,
        substr(created_at, 1, 10) AS note_date,
        substr(created_at, 12, 5) AS note_time
        FROM ticket_notes WHERE ticket_id = ? ORDER BY created_at DESC""",
        (ticket_id,),
    ).fetchall()
    connection.close()
    return render_template("technician/detail.html", active_page="my_tickets", ticket=ticket, notes=notes)


def get_attempt_status(scope, address):
    """Return (count, reset_time) or None for a persistent attempt record."""
    now = int(time.time())
    connection = get_db()
    attempt = connection.execute(
        "SELECT count, reset_at FROM security_attempts WHERE scope = ? AND address = ?",
        (scope, address),
    ).fetchone()
    if attempt and now >= attempt["reset_at"]:
        connection.execute(
            "DELETE FROM security_attempts WHERE scope = ? AND address = ?",
            (scope, address),
        )
        connection.commit()
        connection.close()
        return None
    connection.close()
    if attempt:
        return attempt["count"], attempt["reset_at"]
    return None


def login_lock_remaining(staff_id):
    """Return remaining lockout seconds for this Staff ID only."""
    normalized_id = staff_id.strip().upper()
    attempt = get_attempt_status("login_account", normalized_id)
    if attempt and attempt[0] >= 6:
        return max(1, attempt[1] - int(time.time()))
    return 0


def start_account_lockout(staff_id):
    """Turn the fifth failed attempt into a sixth-attempt 15-minute lockout."""
    normalized_id = staff_id.strip().upper()
    reset_at = int(time.time()) + 900
    connection = get_db()
    connection.execute(
        "INSERT INTO security_attempts (scope, address, count, reset_at) VALUES (?, ?, 6, ?) "
        "ON CONFLICT(scope, address) DO UPDATE SET count = 6, reset_at = excluded.reset_at",
        ("login_account", normalized_id, reset_at),
    )
    connection.commit()
    connection.close()
    return 900


def get_remaining_login_attempts(staff_id):
    """Return the number of incorrect attempts still allowed for this Staff ID."""
    normalized_id = staff_id.strip().upper()
    attempt = get_attempt_status("login_account", normalized_id)
    if not attempt:
        return 5
    return max(0, 5 - attempt[0])


def format_lockout_time(seconds):
    """Format a remaining lockout in simple minutes and seconds."""
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    if minutes:
        if remaining_seconds:
            return f"{minutes} minute{'s' if minutes != 1 else ''} {remaining_seconds} second{'s' if remaining_seconds != 1 else ''}"
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{remaining_seconds} second{'s' if remaining_seconds != 1 else ''}"


def record_failed_login(staff_id):
    """Record a failed attempt for this Staff ID only."""
    normalized_id = staff_id.strip().upper()
    now = int(time.time())
    connection = get_db()
    attempt = connection.execute(
        "SELECT count, reset_at FROM security_attempts WHERE scope = ? AND address = ?",
        ("login_account", normalized_id),
    ).fetchone()
    if not attempt or now >= attempt["reset_at"]:
        connection.execute(
            "INSERT INTO security_attempts (scope, address, count, reset_at) VALUES (?, ?, 1, ?) "
            "ON CONFLICT(scope, address) DO UPDATE SET count = 1, reset_at = excluded.reset_at",
            ("login_account", normalized_id, now + 900),
        )
    else:
        next_count = min(5, attempt["count"] + 1)
        connection.execute(
            "UPDATE security_attempts SET count = ? WHERE scope = ? AND address = ?",
            (next_count, "login_account", normalized_id),
        )
    connection.commit()
    connection.close()


def clear_failed_logins(staff_id=""):
    """Clear failed attempts after successful login for this Staff ID."""
    normalized_id = staff_id.strip().upper()
    connection = get_db()
    connection.execute(
        "DELETE FROM security_attempts WHERE scope = ? AND address = ?",
        ("login_account", normalized_id),
    )
    connection.commit()
    connection.close()


def login_is_limited(staff_id=""):
    """Check whether Staff ID or IP is temporarily locked."""
    return bool(login_lock_remaining(staff_id))


def is_attempt_limited(scope, window_seconds=900, maximum=5):
    """Check a persistent attempt counter for the current IP address."""
    address = request.remote_addr or "unknown"
    now = int(time.time())
    connection = get_db()
    attempt = connection.execute(
        "SELECT count, reset_at FROM security_attempts WHERE scope = ? AND address = ?",
        (scope, address),
    ).fetchone()
    if attempt and now >= attempt["reset_at"]:
        connection.execute(
            "DELETE FROM security_attempts WHERE scope = ? AND address = ?",
            (scope, address),
        )
        connection.commit()
        connection.close()
        return False
    connection.close()
    return bool(attempt and attempt["count"] >= maximum)


def record_failed_attempt(scope, window_seconds=900, address=None):
    """Record one failed attempt in SQLite so it survives restarts."""
    if address is None:
        address = request.remote_addr or "unknown"
    now = int(time.time())
    connection = get_db()
    attempt = connection.execute(
        "SELECT count, reset_at FROM security_attempts WHERE scope = ? AND address = ?",
        (scope, address),
    ).fetchone()
    if not attempt or now >= attempt["reset_at"]:
        connection.execute(
            "INSERT INTO security_attempts (scope, address, count, reset_at) VALUES (?, ?, 1, ?) "
            "ON CONFLICT(scope, address) DO UPDATE SET count = 1, reset_at = excluded.reset_at",
            (scope, address, now + window_seconds),
        )
    else:
        connection.execute(
            "UPDATE security_attempts SET count = count + 1 WHERE scope = ? AND address = ?",
            (scope, address),
        )
    connection.commit()
    connection.close()


def clear_failed_attempts(scope, address=None):
    """Clear failed attempts after a successful match."""
    if address is None:
        address = request.remote_addr or "unknown"
    connection = get_db()
    connection.execute(
        "DELETE FROM security_attempts WHERE scope = ? AND address = ?",
        (scope, address),
    )
    connection.commit()
    connection.close()


def tracking_is_limited():
    """Check whether this IP has exceeded five recent tracking attempts."""
    return is_attempt_limited("track")


with app.app_context():
    init_db()


if __name__ == "__main__":
    debug_enabled = not production_mode and os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_enabled)
