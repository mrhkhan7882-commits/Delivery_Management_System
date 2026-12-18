"""Regression tests for SQLite persistence and administrator authentication."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from auth import authenticate, change_admin_password, create_admin, hash_password, require_role, verify_password
from storage import Repository


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "delivery.sqlite3"
        self.repository = Repository(self.database)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_fresh_database_seeds_defaults_once(self):
        default_drivers = {"D1": {"name": "Ali", "available": True}}
        default_tasks = [{"id": "T1", "status": "pending"}]
        first = self.repository.load_state(default_drivers, default_tasks)
        self.assertEqual(first, (default_drivers, default_tasks))

        saved_drivers = {"D2": {"name": "Ahmed", "available": False}}
        saved_tasks = [{"id": "T2", "status": "assigned"}]
        self.repository.save_state(saved_drivers, saved_tasks)

        reopened = Repository(self.database)
        self.assertEqual(
            reopened.load_state(default_drivers, default_tasks),
            (saved_drivers, saved_tasks),
        )

    def test_empty_state_is_not_reseeded_after_initialization(self):
        defaults = {"D1": {"name": "Starter"}}
        self.repository.load_state(defaults, [{"id": "T1"}])
        self.repository.save_state({}, [])
        self.assertEqual(self.repository.load_state(defaults, [{"id": "T1"}]), ({}, []))

    def test_salted_password_hash_and_verification(self):
        first = hash_password("correct horse battery")
        second = hash_password("correct horse battery")
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("correct horse battery", first))
        self.assertFalse(verify_password("incorrect password", first))

    def test_password_policy(self):
        with self.assertRaises(ValueError):
            hash_password("too short")

    def test_initial_admin_authentication_and_authorization(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        session = authenticate(self.repository, "admin", "a-strong-admin-password")
        self.assertIsNotNone(session)
        self.assertEqual(session.role, "admin")
        self.assertIsNone(authenticate(self.repository, "admin", "wrong-password"))
        self.assertTrue(require_role(session, "admin"))
        with self.assertRaises(PermissionError):
            require_role(None, "admin")

    def test_second_initial_admin_is_rejected(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        with self.assertRaises(ValueError):
            create_admin(self.repository, "other", "another-strong-password")

    def test_five_failed_logins_lock_account_persistently(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        for attempt in range(5):
            self.assertIsNone(
                authenticate(self.repository, "admin", "wrong-password", now=1000 + attempt)
            )
        state = self.repository.get_login_attempt_state("admin")
        self.assertEqual(state["failed_attempts"], 5)
        self.assertEqual(state["locked_until"], 1000 + 4 + 900)

        reopened = Repository(self.database)
        self.assertIsNone(
            authenticate(reopened, "admin", "a-strong-admin-password", now=1000 + 5)
        )

    def test_lockout_expires_after_fifteen_minutes(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        for attempt in range(5):
            authenticate(self.repository, "admin", "wrong-password", now=2000 + attempt)
        session = authenticate(
            self.repository, "admin", "a-strong-admin-password", now=2000 + 4 + 900
        )
        self.assertIsNotNone(session)
        self.assertEqual(self.repository.get_login_attempt_state("admin"),
                         {"failed_attempts": 0, "locked_until": 0.0})

    def test_successful_login_clears_failures_before_lockout(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        for attempt in range(3):
            authenticate(self.repository, "admin", "wrong-password", now=3000 + attempt)
        self.assertEqual(
            self.repository.get_login_attempt_state("admin")["failed_attempts"], 3
        )
        self.assertIsNotNone(
            authenticate(self.repository, "admin", "a-strong-admin-password", now=3010)
        )
        self.assertEqual(self.repository.get_login_attempt_state("admin"),
                         {"failed_attempts": 0, "locked_until": 0.0})

    def test_lockout_is_case_insensitive_for_username(self):
        create_admin(self.repository, "Admin", "a-strong-admin-password")
        for attempt in range(5):
            authenticate(self.repository, "ADMIN", "wrong-password", now=4000 + attempt)
        self.assertIsNone(
            authenticate(self.repository, "admin", "a-strong-admin-password", now=4010)
        )


    def test_backup_and_restore_round_trip(self):
        drivers = {"D1": {"name": "Ali", "available": True}}
        tasks = [{"id": "T1", "status": "pending"}]
        self.repository.save_state(drivers, tasks)
        backup = Path(self.temp_dir.name) / "backups" / "snapshot.sqlite3"
        backup.parent.mkdir()
        self.repository.backup_to(backup)

        self.repository.save_state({"D2": {"name": "Sara"}}, [{"id": "T2"}])
        self.repository.restore_from(backup)
        restored = Repository(self.database)
        self.assertEqual(restored.load_state({}, []), (drivers, tasks))

    def test_backup_refuses_to_overwrite_existing_file(self):
        backup = Path(self.temp_dir.name) / "existing.sqlite3"
        backup.write_bytes(b"keep this file")
        with self.assertRaises(FileExistsError):
            self.repository.backup_to(backup)
        self.assertEqual(backup.read_bytes(), b"keep this file")

    def test_backup_refuses_live_database_as_destination(self):
        with self.assertRaises(ValueError):
            self.repository.backup_to(self.database)

    def test_restore_rejects_invalid_backup_without_changing_live_database(self):
        self.repository.save_state({"D1": {"name": "Original"}}, [{"id": "T1"}])
        before = self.repository.load_state({}, [])
        invalid_backup = Path(self.temp_dir.name) / "invalid.sqlite3"
        invalid_backup.write_bytes(b"not a sqlite database")
        with self.assertRaises(sqlite3.DatabaseError):
            self.repository.restore_from(invalid_backup)
        self.assertEqual(Repository(self.database).load_state({}, []), before)

    def test_restore_rejects_database_missing_application_tables(self):
        incomplete = Path(self.temp_dir.name) / "incomplete.sqlite3"
        with sqlite3.connect(incomplete) as connection:
            connection.execute("CREATE TABLE unrelated (value TEXT)")
        with self.assertRaises(sqlite3.DatabaseError):
            self.repository.restore_from(incomplete)


    def test_admin_can_change_password_after_current_password_verification(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        change_admin_password(
            self.repository, "admin", "a-strong-admin-password",
            "a-different-strong-password"
        )
        self.assertIsNone(authenticate(self.repository, "admin", "a-strong-admin-password"))
        self.assertIsNotNone(authenticate(self.repository, "admin", "a-different-strong-password"))

    def test_admin_password_change_rejects_wrong_current_password(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        with self.assertRaisesRegex(ValueError, "Current password"):
            change_admin_password(
                self.repository, "admin", "wrong-current-password",
                "a-different-strong-password"
            )
        self.assertIsNotNone(authenticate(self.repository, "admin", "a-strong-admin-password"))

    def test_admin_password_change_rejects_reusing_current_password(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        with self.assertRaisesRegex(ValueError, "different"):
            change_admin_password(
                self.repository, "admin", "a-strong-admin-password",
                "a-strong-admin-password"
            )


    def test_authentication_events_are_audited_without_credentials(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        authenticate(self.repository, "admin", "wrong-password", now=5000)
        authenticate(self.repository, "admin", "a-strong-admin-password", now=5001)
        events = self.repository.list_audit_events()
        self.assertEqual([event["outcome"] for event in events[:2]], ["success", "failure"])
        self.assertTrue(all("password" not in str(event).lower() for event in events))

    def test_audit_event_limit_is_validated(self):
        with self.assertRaises(ValueError):
            self.repository.list_audit_events(0)
        with self.assertRaises(ValueError):
            self.repository.list_audit_events(1001)

    def test_password_change_is_audited(self):
        create_admin(self.repository, "admin", "a-strong-admin-password")
        change_admin_password(self.repository, "admin", "a-strong-admin-password",
                              "a-different-strong-password")
        event = self.repository.list_audit_events(1)[0]
        self.assertEqual(event["event_type"], "password_change")
        self.assertEqual(event["outcome"], "success")

if __name__ == "__main__":
    unittest.main()
