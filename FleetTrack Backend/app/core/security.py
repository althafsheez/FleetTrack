"""Password hashing and signed session cookies.

Sessions are stateless: the cookie carries the user id, expiry and a fingerprint of the user's
stored password, signed with HMAC-SHA256. Changing a password changes the fingerprint, which ends
every other session for that user. No session table is needed in the legacy database.
"""
import base64
import binascii
import hashlib
import hmac
import json
import os
import time

from app.core.config import get_settings

_PBKDF2_PREFIX = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 390_000


class InvalidSession(ValueError):
    pass


# ------------------------------------------------------------------ passwords
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERATIONS)
    return "$".join([
        _PBKDF2_PREFIX, str(_PBKDF2_ITERATIONS),
        base64.b64encode(salt).decode(), base64.b64encode(digest).decode(),
    ])


def is_hashed(stored: str | None) -> bool:
    return bool(stored) and stored.startswith(_PBKDF2_PREFIX + "$")


def verify_password(password: str, stored: str | None) -> bool:
    """Accepts PBKDF2 hashes written by this API and the plain-text passwords the desktop app
    left in tbl_User. Both comparisons are constant-time."""
    if not stored:
        return False
    if is_hashed(stored):
        try:
            _, iterations, salt_b64, digest_b64 = stored.split("$")
            digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iterations))
            return hmac.compare_digest(digest, base64.b64decode(digest_b64))
        except (ValueError, TypeError, binascii.Error):
            return False
    return hmac.compare_digest(password.encode(), stored.encode())


def password_for_storage(password: str) -> str:
    return password if get_settings().legacy_plaintext_passwords else hash_password(password)


# ------------------------------------------------------------------ sessions
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _sign(payload: str) -> str:
    key = get_settings().session_secret.encode()
    return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def password_fingerprint(stored_password: str | None) -> str:
    key = get_settings().session_secret.encode()
    return hmac.new(key, (stored_password or "").encode(), hashlib.sha256).hexdigest()[:16]


def create_session_token(*, user_id: int, stored_password: str | None, now: int | None = None) -> str:
    issued = int(time.time() if now is None else now)
    payload = {"v": 1, "sub": user_id, "iat": issued, "exp": issued + get_settings().session_ttl_seconds,
               "pwd": password_fingerprint(stored_password)}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return f"{body}.{_sign(body)}"


def decode_session_token(token: str, now: int | None = None) -> dict:
    try:
        body, signature = token.split(".", 1)
        if not hmac.compare_digest(signature, _sign(body)):
            raise InvalidSession("Bad signature")
        payload = json.loads(_unb64(body))
        if payload.get("v") != 1 or int(payload["exp"]) <= int(time.time() if now is None else now):
            raise InvalidSession("Session expired")
        return payload
    except InvalidSession:
        raise
    except (ValueError, KeyError, TypeError, binascii.Error, json.JSONDecodeError) as exc:
        raise InvalidSession("Malformed session") from exc
