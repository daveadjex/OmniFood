"""
Standalone script to initialize or repair the database schema.

You normally don't need to run this manually because the Flask app calls
`init_db()` on startup, but it's handy if you want to reset/repair the DB
without starting the server.
"""
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Create tables if they don't exist
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            email TEXT UNIQUE,
            password TEXT,
            diet TEXT,
            dislikes TEXT,
            plan TEXT
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS meal_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            meals TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
        """
    )

    # Basic migration: ensure all expected columns exist on the users table
    cur.execute("PRAGMA table_info(users)")
    existing_cols = {row[1] for row in cur.fetchall()}

    required_user_columns = [
        ("name", "TEXT"),
        ("email", "TEXT"),
        ("password", "TEXT"),
        ("diet", "TEXT"),
        ("dislikes", "TEXT"),
        ("plan", "TEXT"),
    ]

    for col_name, col_type in required_user_columns:
        if col_name not in existing_cols:
            cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print("Database initialized or repaired at", DB_PATH)
