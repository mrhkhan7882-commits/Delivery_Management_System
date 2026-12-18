"""Regression tests for SQLite persistence and administrator authentication."""
import tempfile
import unittest
from pathlib import Path

from auth import authenticate, create_admin, hash_password, require_role, verify_password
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


if __name__ == "__main__":
    unittest.main()
