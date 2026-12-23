"""
Authentication, account validation and role-based authorisation.

Only account and institutional metadata are handled here. Result data never
reaches the server.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from typing import Optional

from fastapi import Request

ROLE_KV = "KV"
ROLE_RO = "RO"
ROLE_SUPERADMIN = "SUPERADMIN"

STATUS_PENDING = "PENDING"
STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"
STATUS_SUSPENDED = "SUSPENDED"
STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_SUSPENDED)

_PBKDF2_ITERATIONS = 390_000

# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except Exception:
        return False


# A fixed dummy hash used to keep login timing similar for unknown e-mails.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(12))


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_KV_CODE_RE = re.compile(r"^[A-Za-z0-9\-/]{1,20}$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email or "")) and len(email) <= 254


def normalize_mobile(mobile: str) -> str:
    m = re.sub(r"[\s\-()]", "", mobile or "")
    if m.startswith("+91"):
        m = m[3:]
    elif m.startswith("91") and len(m) == 12:
        m = m[2:]
    elif m.startswith("0") and len(m) == 11:
        m = m[1:]
    return m


def password_error(pw: str) -> str:
    """Message for an unacceptable new password ("" when it is fine)."""
    if len(pw or "") < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "Password must be at least 8 characters and contain letters and numbers."
    return "Password is too long." if len(pw) > 128 else ""


def validate_registration(data: dict, role: str) -> dict:
    """Returns {field: message} for invalid fields (empty dict when valid)."""
    errors = {}
    name = (data.get("name") or "").strip()
    if not (2 <= len(name) <= 150):
        errors["name"] = "Enter the full name of the registering person."
    if not (2 <= len((data.get("designation") or "").strip()) <= 150):
        errors["designation"] = "Enter the designation."
    if not _MOBILE_RE.match(normalize_mobile(data.get("mobile", ""))):
        errors["mobile"] = "Enter a valid 10-digit mobile number."
    email = normalize_email(data.get("email", ""))
    if not _EMAIL_RE.match(email) or len(email) > 254:
        errors["email"] = "Enter a valid work e-mail address."
    pw = data.get("password") or ""
    if password_error(pw):
        errors["password"] = password_error(pw)
    if pw and data.get("password_confirm") is not None and pw != data.get("password_confirm"):
        errors["password_confirm"] = "Passwords do not match."
    if role == ROLE_KV:
        if not data.get("kv_id"):
            if not (data.get("claimed_kv_name") or "").strip():
                errors["kv"] = "Select your Kendriya Vidyalaya (or enter its name if it is not listed)."
            if not _KV_CODE_RE.match((data.get("claimed_kv_code") or "").strip()):
                errors["claimed_kv_code"] = "Enter the registered KV Code."
            if not data.get("region_id"):
                errors["region_id"] = "Select the mapped Regional Office."
    elif role == ROLE_RO:
        if not data.get("region_id"):
            errors["region_id"] = "Select the Regional Office."
    else:
        errors["role"] = "Choose KV or Regional Office registration."
    return errors


# ---------------------------------------------------------------------------
# Temporary passwords
# ---------------------------------------------------------------------------

_WORDS = ("apple bamboo banana basket bridge butter candle carrot cherry circle coffee cotton desert eagle engine "
          "forest garden guitar hammer honey island jungle kitten ladder lemon lotus mango marble meadow mirror monsoon "
          "mountain orange parrot pencil pepper pigeon planet pocket potato rabbit river rocket saffron silver spoon "
          "summer sunset temple ticket tiger tomato tulip valley velvet village violet walnut window winter").split()


def temporary_password() -> str:
    """Easy to read out on the phone, e.g. "mango48271". Guessing is prevented by the login limits."""
    return f"{secrets.choice(_WORDS)}{secrets.randbelow(90000) + 10000}"


# ---------------------------------------------------------------------------
# Rate limiting (in-process; adequate for a single application instance)
# ---------------------------------------------------------------------------

class RateLimiter:
    def __init__(self, max_events: int, window_seconds: int):
        self.max_events = max_events
        self.window = window_seconds
        self._events = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """Record an event; returns False if the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            q = [t for t in self._events.get(key, []) if now - t < self.window]
            if len(q) >= self.max_events:
                self._events[key] = q
                return False
            q.append(now)
            self._events[key] = q
            if len(self._events) > 10000:
                self._events = {k: v for k, v in self._events.items() if v and now - v[-1] < self.window}
            return True

    def is_limited(self, key: str) -> bool:
        """True if the key has reached its limit (does not record an event)."""
        now = time.monotonic()
        with self._lock:
            return len([t for t in self._events.get(key, []) if now - t < self.window]) >= self.max_events

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


# Only FAILED logins are counted, so many staff behind one office network can still sign in.
login_email_limiter = RateLimiter(max_events=10, window_seconds=15 * 60)
login_ip_limiter = RateLimiter(max_events=40, window_seconds=15 * 60)
# Password help: requests per e-mail / network, and wrong current passwords or reset links
reset_email_limiter = RateLimiter(max_events=3, window_seconds=60 * 60)
reset_ip_limiter = RateLimiter(max_events=20, window_seconds=60 * 60)
password_limiter = RateLimiter(max_events=10, window_seconds=15 * 60)
register_limiter = RateLimiter(max_events=int(os.getenv("REGISTRATION_RATE_LIMIT", "30")), window_seconds=60 * 60)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------

def login_session(request: Request, user) -> None:
    request.session.pop("uid", None)
    request.session["uid"] = user.id
    request.session["av"] = user.auth_version


def logout_session(request: Request) -> None:
    request.session.pop("uid", None)
    request.session.pop("av", None)
    request.session.pop("must_pw", None)


def load_current_user(request: Request, db) -> Optional[object]:
    """Return the approved, session-authenticated user or None (and clear stale sessions)."""
    from models import User
    uid = request.session.get("uid")
    if not uid:
        return None
    user = db.query(User).filter(User.id == uid).first()
    if not user or user.status != STATUS_APPROVED or request.session.get("av") != user.auth_version:
        logout_session(request)
        return None
    return user


def user_scope(user) -> str:
    """Key under which this user's data is kept in the browser's local storage."""
    if not user:
        return "guest"
    return f"{user.role.lower()}:{user.id}"
