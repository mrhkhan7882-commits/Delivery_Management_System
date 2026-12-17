import json
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).with_name('delivery_management.db')


class Repository:
    """Persist the existing driver and delivery dictionaries in SQLite."""

    def __init__(self, db_path=DEFAULT_DB_PATH):
        self.db_path = str(db_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connect() as connection:
            connection.executescript(
                'CREATE TABLE IF NOT EXISTS drivers ('
                'driver_id TEXT PRIMARY KEY, data TEXT NOT NULL);'
                'CREATE TABLE IF NOT EXISTS deliveries ('
                'task_id TEXT PRIMARY KEY, data TEXT NOT NULL);'
            )

    def load_state(self, default_drivers, default_deliveries):
        """Load saved data; seed starter records only when the database is empty."""
        with self._connect() as connection:
            driver_rows = connection.execute(
                'SELECT driver_id, data FROM drivers ORDER BY driver_id'
            ).fetchall()
            task_rows = connection.execute(
                'SELECT task_id, data FROM deliveries ORDER BY task_id'
            ).fetchall()
            if not driver_rows and not task_rows:
                self.save_state(default_drivers, default_deliveries, connection)
                return dict(default_drivers), [dict(task) for task in default_deliveries]
            drivers = {row['driver_id']: json.loads(row['data']) for row in driver_rows}
            deliveries = [json.loads(row['data']) for row in task_rows]
            return drivers, deliveries

    def save_state(self, drivers, deliveries, connection=None):
        """Atomically replace saved state, rejecting non-JSON/non-finite data."""
        owns_connection = connection is None
        connection = connection or self._connect()
        try:
            with connection:
                connection.execute('DELETE FROM drivers')
                connection.execute('DELETE FROM deliveries')
                connection.executemany(
                    'INSERT INTO drivers(driver_id, data) VALUES (?, ?)',
                    [(key, json.dumps(value, allow_nan=False)) for key, value in drivers.items()],
                )
                connection.executemany(
                    'INSERT INTO deliveries(task_id, data) VALUES (?, ?)',
                    [(task['id'], json.dumps(task, allow_nan=False)) for task in deliveries],
                )
        finally:
            if owns_connection:
                connection.close()
