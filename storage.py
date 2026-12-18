import json
import os
import sqlite3
import tempfile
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

            connection.execute(
                "CREATE TABLE IF NOT EXISTS audit_events ("
                "event_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "occurred_at TEXT NOT NULL, username TEXT NOT NULL, "
                "event_type TEXT NOT NULL, outcome TEXT NOT NULL, details TEXT NOT NULL DEFAULT '')"
            )


    def backup_to(self, destination):
        """Create a consistent SQLite backup without overwriting an existing file."""
        destination = Path(destination).expanduser().resolve()
        source_path = Path(self.db_path).expanduser().resolve()
        if destination == source_path:
            raise ValueError("Backup destination must differ from the live database.")
        if not destination.parent.is_dir():
            raise FileNotFoundError("Backup directory does not exist.")
        # Exclusive creation prevents accidentally overwriting an earlier backup.
        with destination.open("xb"):
            pass
        source = target = None
        try:
            source = self._connect()
            target = sqlite3.connect(str(destination))
            source.backup(target)
            result = target.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise sqlite3.DatabaseError("Created backup failed SQLite integrity_check.")
        except Exception:
            if destination.exists():
                destination.unlink()
            raise
        finally:
            if target is not None:
                target.close()
            if source is not None:
                source.close()
        return destination

    def restore_from(self, backup_path):
        """Validate a backup and atomically replace the live database with it."""
        backup_path = Path(backup_path).expanduser().resolve()
        database_path = Path(self.db_path).expanduser().resolve()
        if backup_path == database_path:
            raise ValueError("Restore source must differ from the live database.")
        if not backup_path.is_file():
            raise FileNotFoundError("Backup file does not exist.")

        required_tables = {"drivers", "deliveries", "users", "app_meta", "login_attempts"}
        source = None
        temporary_path = None
        try:
            source = sqlite3.connect("file:" + backup_path.as_posix() + "?mode=ro", uri=True)
            integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise sqlite3.DatabaseError("Backup failed SQLite integrity_check.")
            tables = {
                row[0] for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if not required_tables.issubset(tables):
                raise sqlite3.DatabaseError("Backup is missing required application tables.")

            if not database_path.parent.is_dir():
                raise FileNotFoundError("Database directory does not exist.")
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=database_path.name + ".restore-",
                suffix=".tmp",
                dir=str(database_path.parent),
            )
            os.close(descriptor)
            temporary_path = Path(temporary_name)
            target = sqlite3.connect(str(temporary_path))
            try:
                source.backup(target)
                restored_integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
                if restored_integrity != "ok":
                    raise sqlite3.DatabaseError("Restored copy failed SQLite integrity_check.")
            finally:
                target.close()
        except Exception:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
            raise
        finally:
            if source is not None:
                source.close()

        # The temporary file is in the same directory, making replacement atomic
        # on the same filesystem. Call only when the application is not running.
        os.replace(temporary_path, database_path)
        return database_path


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

    def update_password_hash(self, username, password_hash):
        """Replace an existing administrator password hash."""
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                "UPDATE users SET password_hash = ? WHERE username = ? AND active = 1 AND role = 'admin'",
                (password_hash, username),
            )
            if cursor.rowcount != 1:
                raise ValueError("Administrator account was not found or is inactive.")
            connection.execute("DELETE FROM login_attempts WHERE username = ?", (username,))

    def record_audit_event(self, username, event_type, outcome, details="", occurred_at=None):
        """Persist a security event without storing credentials or sensitive payloads."""
        import datetime
        timestamp = occurred_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO audit_events(occurred_at, username, event_type, outcome, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (timestamp, username[:80], event_type[:80], outcome[:40], details[:240]),
            )

    def list_audit_events(self, limit=100):
        """Return the newest audit events, bounded to a safe result size."""
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
            raise ValueError("Audit event limit must be between 1 and 1000.")
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(
                "SELECT event_id, occurred_at, username, event_type, outcome, details "
                "FROM audit_events ORDER BY event_id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(row) for row in rows]
