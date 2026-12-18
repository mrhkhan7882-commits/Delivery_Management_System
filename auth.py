"""Password hashing and administrator authentication with persistent lockout."""
import hashlib
import hmac
import os
import time
from dataclasses import dataclass

PBKDF2_ITERATIONS = 310_000
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 15 * 60


@dataclass(frozen=True)
class Session:
    username: str
    role: str


def hash_password(password, *, salt=None):
    """Return a salted PBKDF2-HMAC-SHA256 password hash."""
    if not isinstance(password, str) or len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS, salt.hex(), digest.hex()
    )


def verify_password(password, encoded_hash):
    """Verify a password using constant-time digest comparison."""
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded_hash.split("$")
        if algorithm != "pbkdf2_sha256" or not isinstance(password, str):
            return False
        rounds = int(iterations)
        if rounds < 100_000 or rounds > 2_000_000:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), rounds
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (AttributeError, TypeError, ValueError):
        return False


def create_admin(repository, username, password):
    """Create the one initial administrator account."""
    if not isinstance(username, str) or not username.strip() or len(username.strip()) > 80:
        raise ValueError("Username must contain 1-80 characters.")
    repository.create_initial_admin(username.strip(), hash_password(password))


def authenticate(repository, username, password, *, now=None):
    """Authenticate an administrator and enforce a persistent per-username lockout."""
    if not isinstance(username, str) or not username.strip() or len(username.strip()) > 80:
        return None
    username = username.strip()
    now = time.time() if now is None else now

    state = repository.get_login_attempt_state(username)
    if state["locked_until"] > now:
        repository.record_audit_event(username, "login", "blocked", "Account lockout active")
        return None

    user = repository.get_user(username)
    valid_user = bool(user and user["active"] and user["role"] == "admin")
    encoded_hash = user["password_hash"] if valid_user else hash_password(
        "dummy-password-used-for-timing"
    )
    password_matches = verify_password(password, encoded_hash)

    if not valid_user or not password_matches:
        repository.record_login_failure(
            username, now, MAX_LOGIN_ATTEMPTS, LOGIN_LOCKOUT_SECONDS
        )
        repository.record_audit_event(username, "login", "failure")
        return None

    repository.clear_login_attempts(username)
    repository.record_audit_event(username, "login", "success")
    return Session(user["username"], user["role"])


def require_role(session, *allowed_roles):
    """Raise PermissionError unless the session has an explicitly allowed role."""
    if session is None or session.role not in allowed_roles:
        raise PermissionError("Your account does not have permission for this action.")
    return True


def change_admin_password(repository, username, current_password, new_password):
    """Change an administrator password only after verifying the current password."""
    user = repository.get_user(username)
    if not user or not user["active"] or user["role"] != "admin":
        raise ValueError("Administrator account was not found or is inactive.")
    if not verify_password(current_password, user["password_hash"]):
        raise ValueError("Current password is incorrect.")
    if verify_password(new_password, user["password_hash"]):
        raise ValueError("New password must be different from the current password.")
    new_hash = hash_password(new_password)
    repository.update_password_hash(username, new_hash)
    repository.record_audit_event(username, "password_change", "success")
