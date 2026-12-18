import json
import sqlite3
from contextlib import closing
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
        with closing(self._connect()) as connection, connection:
            connection.executescript(
                "CREATE TABLE IF NOT EXISTS drivers (driver_id TEXT PRIMARY KEY, data TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS deliveries (task_id TEXT PRIMARY KEY, data TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY COLLATE NOCASE, "
                "password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role = 'admin'), "
                "active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)));"
                "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS login_attempts ("
                "username TEXT PRIMARY KEY COLLATE NOCASE, "
                "failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK(failed_attempts >= 0), "
                "locked_until REAL NOT NULL DEFAULT 0 CHECK(locked_until >= 0))"
            )

    def load_state(self, default_drivers, default_deliveries):
        """Load saved records, seeding starter data exactly once for a new DB."""
        with closing(self._connect()) as connection, connection:
            initialized = connection.execute(
                "SELECT value FROM app_meta WHERE key = ?", ("state_initialized",)
            ).fetchone()
            if initialized is None:
                self.save_state(default_drivers, default_deliveries, connection)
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
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if count:
                raise ValueError("Initial administrator setup has already been completed.")
            connection.execute(
                "INSERT INTO users(username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, "admin"),
            )

    def get_user(self, username):
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT username, password_hash, role, active FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else None

    def user_count(self):
        with closing(self._connect()) as connection, connection:
            return connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]


    def get_login_attempt_state(self, username):
        """Return persisted failed-login count and lock expiry for a username."""
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT failed_attempts, locked_until FROM login_attempts WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else {"failed_attempts": 0, "locked_until": 0.0}

    def record_login_failure(self, username, now, max_attempts, lockout_seconds):
        """Record a failed login and persist a temporary lock at the threshold."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT failed_attempts, locked_until FROM login_attempts WHERE username = ?",
                (username,),
            ).fetchone()
            attempts = 0 if row is None or (row["locked_until"] > 0 and row["locked_until"] <= now) else row["failed_attempts"]
            locked_until = row["locked_until"] if row is not None else 0.0
            if locked_until > now:
                return locked_until
            attempts += 1
            locked_until = now + lockout_seconds if attempts >= max_attempts else 0.0
            connection.execute(
                "INSERT INTO login_attempts(username, failed_attempts, locked_until) "
                "VALUES (?, ?, ?) ON CONFLICT(username) DO UPDATE SET "
                "failed_attempts = excluded.failed_attempts, locked_until = excluded.locked_until",
                (username, attempts, locked_until),
            )
            return locked_until

    def clear_login_attempts(self, username):
        """Clear the failed-login counter after a successful authentication."""
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM login_attempts WHERE username = ?", (username,))
