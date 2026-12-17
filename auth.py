"""Password hashing and authentication for the local console application."""
import hashlib
import hmac
import os
from dataclasses import dataclass

PBKDF2_ITERATIONS = 310_000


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
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (AttributeError, TypeError, ValueError):
        return False


def create_admin(repository, username, password):
    """Create the first administrator only; subsequent accounts need a future admin workflow."""
    if repository.user_count() != 0:
        raise ValueError("Initial administrator setup has already been completed.")
    if not isinstance(username, str) or not username.strip() or len(username) > 80:
        raise ValueError("Username must contain 1-80 characters.")
    repository.create_user(username.strip(), hash_password(password), "admin")


def authenticate(repository, username, password):
    """Return an admin session for valid credentials, otherwise None."""
    user = repository.get_user(username.strip()) if isinstance(username, str) else None
    if not user or not user["active"] or user["role"] != "admin":
        return None
    if not isinstance(password, str) or not verify_password(password, user["password_hash"]):
        return None
    return Session(user["username"], user["role"])


def require_role(session, *allowed_roles):
    """Raise PermissionError unless the session has an explicitly allowed role."""
    if session is None or session.role not in allowed_roles:
        raise PermissionError("Your account does not have permission for this action.")
    return True
