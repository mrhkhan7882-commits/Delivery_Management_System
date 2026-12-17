import json
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).with_name("delivery_management.db")


class Repository:
    """Persist operational data and local user accounts in SQLite."""

    def __init__(self, db_path=DEFAULT_DB_PATH):
        self.db_path = str(db_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self):
        with self._connect() as connection:
            connection.executescript(
                "CREATE TABLE IF NOT EXISTS drivers (driver_id TEXT PRIMARY KEY, data TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS deliveries (task_id TEXT PRIMARY KEY, data TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY COLLATE NOCASE, "
                "password_hash TEXT NOT NULL, role TEXT NOT NULL, "
                "active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)));"
                "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            )

    def load_state(self, default_drivers, default_deliveries):
        """Load saved records, seeding starter data exactly once for a new DB."""
        with self._connect() as connection:
            initialized = connection.execute(
                "SELECT value FROM app_meta WHERE key = ?", ("state_initialized",)
            ).fetchone()
            if initialized is None:
                self.save_state(default_drivers, default_deliveries, connection)
                connection.execute(
                    "INSERT INTO app_meta(key, value) VALUES (?, ?)",
                    ("state_initialized", "1"),
                )
                return dict(default_drivers), [dict(task) for task in default_deliveries]
            driver_rows = connection.execute(
                "SELECT driver_id, data FROM drivers ORDER BY driver_id"
            ).fetchall()
            task_rows = connection.execute(
                "SELECT task_id, data FROM deliveries ORDER BY task_id"
            ).fetchall()
            drivers = {row["driver_id"]: json.loads(row["data"]) for row in driver_rows}
            deliveries = [json.loads(row["data"]) for row in task_rows]
            return drivers, deliveries

    def save_state(self, drivers, deliveries, connection=None):
        """Atomically replace saved state and reject non-finite JSON values."""
        owns_connection = connection is None
        connection = connection or self._connect()
        try:
            with connection:
                connection.execute("DELETE FROM drivers")
                connection.execute("DELETE FROM deliveries")
                connection.executemany(
                    "INSERT INTO drivers(driver_id, data) VALUES (?, ?)",
                    [(key, json.dumps(value, allow_nan=False)) for key, value in drivers.items()],
                )
                connection.executemany(
                    "INSERT INTO deliveries(task_id, data) VALUES (?, ?)",
                    [(task["id"], json.dumps(task, allow_nan=False)) for task in deliveries],
                )
                connection.execute(
                    "INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)",
                    ("state_initialized", "1"),
                )
        finally:
            if owns_connection:
                connection.close()

    def create_initial_admin(self, username, password_hash):
        """Atomically create the first administrator account exactly once."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if count:
                raise ValueError("Initial administrator setup has already been completed.")
            connection.execute(
                "INSERT INTO users(username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, "admin"),
            )

    def get_user(self, username):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT username, password_hash, role, active FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else None

    def user_count(self):
        with self._connect() as connection:
            return connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
