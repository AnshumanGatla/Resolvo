import os
import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith("postgres")


def get_database_path():
    instance_dir = BASE_DIR / "instance"
    instance_dir.mkdir(parents=True, exist_ok=True)
    return instance_dir / "database.db"


def get_connection():
    if IS_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)

    connection = sqlite3.connect(str(get_database_path()))
    connection.row_factory = sqlite3.Row
    return connection


def sql(query):
    return query.replace("?", "%s") if IS_POSTGRES else query


def fetchall(connection, query, parameters=()):
    return connection.execute(sql(query), parameters).fetchall()


def fetchone(connection, query, parameters=()):
    return connection.execute(sql(query), parameters).fetchone()


def create_tables():
    connection = get_connection()

    if IS_POSTGRES:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(50) UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role VARCHAR(20) NOT NULL CHECK (role IN ('admin', 'technician')),
                full_name VARCHAR(100) NOT NULL DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id SERIAL PRIMARY KEY,
                public_reference VARCHAR(30) UNIQUE,
                requester_name VARCHAR(100) NOT NULL,
                requester_email VARCHAR(150),
                category VARCHAR(30) NOT NULL,
                title VARCHAR(150) NOT NULL,
                description TEXT NOT NULL,
                priority VARCHAR(20) NOT NULL DEFAULT 'Medium',
                status VARCHAR(20) NOT NULL DEFAULT 'Open',
                technician_id INTEGER REFERENCES users(id),
                resolution_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ticket_assignments (
                id SERIAL PRIMARY KEY,
                ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
                technician_id INTEGER NOT NULL REFERENCES users(id),
                assigned_by INTEGER REFERENCES users(id),
                assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ticket_updates (
                id SERIAL PRIMARY KEY,
                ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id),
                note TEXT NOT NULL,
                note_type VARCHAR(20) NOT NULL DEFAULT 'progress',
                is_internal BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    else:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'technician')),
                full_name TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                public_reference TEXT UNIQUE,
                requester_name TEXT NOT NULL,
                requester_email TEXT,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'Medium',
                status TEXT NOT NULL DEFAULT 'Open',
                technician_id INTEGER REFERENCES users(id),
                resolution_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ticket_assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
                technician_id INTEGER NOT NULL REFERENCES users(id),
                assigned_by INTEGER REFERENCES users(id),
                assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ticket_updates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id),
                note TEXT NOT NULL,
                note_type TEXT NOT NULL DEFAULT 'progress',
                is_internal INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Add new columns safely to databases created by earlier versions.
        ticket_columns = {row[1] for row in connection.execute("PRAGMA table_info(tickets)").fetchall()}
        ticket_migrations = {
            "public_reference": "ALTER TABLE tickets ADD COLUMN public_reference TEXT",
            "requester_email": "ALTER TABLE tickets ADD COLUMN requester_email TEXT",
            "updated_at": "ALTER TABLE tickets ADD COLUMN updated_at TIMESTAMP",
        }
        for column, statement in ticket_migrations.items():
            if column not in ticket_columns:
                connection.execute(statement)

        user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
        if "full_name" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN full_name TEXT NOT NULL DEFAULT ''")

    connection.commit()

    # Backfill public references for tickets created before references existed.
    rows = fetchall(connection, "SELECT id, public_reference, created_at FROM tickets")
    for row in rows:
        if not row["public_reference"]:
            ticket_id = row["id"]
            created = str(row["created_at"] or "")
            date_part = created[:10].replace("-", "") if len(created) >= 10 else "UNDATED"
            reference = f"RV-{date_part}-{ticket_id:06d}"
            connection.execute(sql("UPDATE tickets SET public_reference = ? WHERE id = ?"), (reference, ticket_id))

    connection.commit()
    connection.close()