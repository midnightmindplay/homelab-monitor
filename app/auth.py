"""Password hashing, recovery codes, and session cookies."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Request, Response

from app import db

COOKIE_NAME = "homelab_session"
SESSION_DAYS = 14
SESSION_MAX_AGE = SESSION_DAYS * 24 * 60 * 60
PBKDF2_ITERATIONS = 600_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,40}$")
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def normalize_username(username: str) -> str:
    return (username or "").strip()


def validate_username(username: str) -> str:
    value = normalize_username(username)
    if not USERNAME_RE.fullmatch(value):
        raise ValueError("Username must be 3 to 40 letters, numbers, dots, underscores, or hyphens")
    return value


def validate_password(password: str) -> str:
    value = password or ""
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(value) > 200:
        raise ValueError("Password is too long")
    return value


def hash_secret(value: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        value.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_secret(value: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        value.encode("utf-8"),
        bytes.fromhex(salt),
        int(iterations),
    ).hex()
    return hmac.compare_digest(candidate, digest)


def generate_recovery_code() -> str:
    raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(16))
    return "-".join(raw[index : index + 4] for index in range(0, 16, 4))


def normalize_recovery_code(code: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", code or "").upper()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_role(role: str) -> str:
    value = (role or "").strip().lower()
    if value not in {"admin", "view"}:
        raise ValueError("Role must be admin or view")
    return value


def create_user(username: str, password: str, role: str = "admin") -> tuple[dict, str]:
    username = validate_username(username)
    password = validate_password(password)
    role = validate_role(role)
    if db.get_user_by_username(username):
        raise ValueError("That username is already taken")
    recovery_code = generate_recovery_code()
    user = db.create_user(
        username=username,
        password_hash=hash_secret(password),
        recovery_hash=hash_secret(normalize_recovery_code(recovery_code)),
        role=role,
    )
    return user, recovery_code


_DUMMY_PASSWORD_HASH = hash_secret("homelab-monitor-dummy-password")


def authenticate(username: str, password: str) -> dict | None:
    user = db.get_user_by_username(normalize_username(username))
    stored = user["password_hash"] if user is not None else _DUMMY_PASSWORD_HASH
    if user is None or not verify_secret(password or "", stored):
        return None
    return user


def reset_password(username: str, recovery_code: str, new_password: str) -> tuple[dict, str]:
    user = db.get_user_by_username(normalize_username(username))
    normalized = normalize_recovery_code(recovery_code)
    if user is None or not verify_secret(normalized, user["recovery_hash"]):
        raise ValueError("Username or recovery code is incorrect")
    new_password = validate_password(new_password)
    next_code = generate_recovery_code()
    db.update_user_secrets(
        user["id"],
        password_hash=hash_secret(new_password),
        recovery_hash=hash_secret(normalize_recovery_code(next_code)),
    )
    db.delete_user_sessions(user["id"])
    refreshed = db.get_user_by_id(user["id"])
    assert refreshed is not None
    return refreshed, next_code


def change_password(user_id: int, current_password: str, new_password: str) -> None:
    user = db.get_user_by_id(user_id)
    if user is None or not verify_secret(current_password or "", user["password_hash"]):
        raise ValueError("Current password is incorrect")
    set_password(user_id, new_password)


def set_password(user_id: int, new_password: str) -> None:
    user = db.get_user_by_id(user_id)
    if user is None:
        raise ValueError("User not found")
    new_password = validate_password(new_password)
    db.update_user_secrets(user_id, password_hash=hash_secret(new_password))
    db.delete_user_sessions(user_id)


def delete_user(user_id: int, actor_id: int) -> None:
    user = db.get_user_by_id(user_id)
    if user is None:
        raise ValueError("User not found")
    if user_id == actor_id:
        raise ValueError("You cannot delete the signed-in account")
    if user.get("role") == "admin":
        admin_count = sum(1 for item in db.list_users() if item.get("role") == "admin")
        if admin_count <= 1:
            raise ValueError("The last admin account cannot be deleted")
    if not db.delete_user(user_id):
        raise ValueError("User not found")


def start_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = utc_now() + timedelta(days=SESSION_DAYS)
    db.purge_expired_sessions()
    db.create_session(hash_token(token), user_id, expires.isoformat())
    return token


def user_from_request(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE_NAME) or ""
    if not token:
        return None
    session = db.get_session(hash_token(token))
    if session is None:
        return None
    expires = datetime.fromisoformat(session["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= utc_now():
        db.delete_session(session["token_hash"])
        return None
    return db.public_user(session["user_id"])


def set_session_cookie(response: Response, token: str, secure: bool = False) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=SESSION_MAX_AGE,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def end_session(request: Request) -> None:
    token = request.cookies.get(COOKIE_NAME) or ""
    if token:
        db.delete_session(hash_token(token))
