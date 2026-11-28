"""Authentication & RBAC primitives for Milestone M2.

Implements the T5 controls from ``docs/THREAT_MODEL.md``:

* Passwords are hashed with ``bcrypt`` (never ``passlib``) at startup from the
  configured credential store and verified with :func:`bcrypt.checkpw` — plain
  text passwords are never compared directly.
* Access tokens are short-lived JWTs signed with ``HS256`` using
  ``settings.JWT_SECRET`` and bounded by ``settings.JWT_EXPIRE_MINUTES``.
* A single :func:`decode_access_token` entry point is shared by the API
  dependency and the HTTP middleware so Bearer-header and HttpOnly-cookie
  transport behave identically.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import bcrypt
import jwt
from starlette.requests import HTTPConnection

from app.core.config import settings
from app.schemas.common import UserRole

# Cookie name used by POST /api/v1/auth/login (frontend never inspects it).
SESSION_COOKIE_NAME = "gitlab_support_session"

# bcrypt only consumes the first 72 bytes; bcrypt>=5 raises on longer inputs, so
# truncate deterministically before hashing/verifying.
_BCRYPT_MAX_BYTES = 72
_BCRYPT_ROUNDS = 12

# Used to keep the unknown-user path roughly constant-time (avoids user
# enumeration through response timing). Deliberately cheap to build.
_DUMMY_HASH: bytes = bcrypt.hashpw(b"invalid-password", bcrypt.gensalt(rounds=4))


@dataclass(frozen=True)
class AuthUserRecord:
    """A configured platform user (credential store entry)."""

    id: str
    username: str
    role: UserRole
    email: Optional[str] = None
    full_name: Optional[str] = None
    password_hashes: Tuple[bytes, ...] = ()

    def as_public_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
        }


@dataclass(frozen=True)
class AuthPrincipal:
    """Authenticated caller derived from a validated JWT."""

    id: str
    username: str
    role: UserRole
    email: Optional[str] = None
    full_name: Optional[str] = None

    def as_public_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
        }


def _to_bytes(password: str) -> bytes:
    raw = password.encode("utf-8")
    return raw[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> bytes:
    """Return a salted bcrypt hash for ``password`` (never the plaintext)."""
    return bcrypt.hashpw(_to_bytes(password), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))


def verify_password(password: str, hashes: Tuple[bytes, ...]) -> bool:
    """Constant-time-ish bcrypt verification against one or more hashes."""
    if not hashes:
        bcrypt.checkpw(_to_bytes(password), _DUMMY_HASH)
        return False
    matched = False
    for candidate in hashes:
        try:
            if bcrypt.checkpw(_to_bytes(password), candidate):
                matched = True
        except ValueError:  # malformed hash -> fail closed
            continue
    return matched


def build_user_store() -> Dict[str, AuthUserRecord]:
    """Hash the configured credentials once and build the username lookup table."""
    specs: List[tuple] = [
        (
            settings.AUTH_REVIEWER_ID,
            settings.AUTH_REVIEWER_USERNAME,
            "reviewer",
            settings.AUTH_REVIEWER_EMAIL,
            settings.AUTH_REVIEWER_FULL_NAME,
            [settings.AUTH_REVIEWER_PASSWORD, settings.AUTH_REVIEWER_PASSWORD_ALT],
        ),
        (
            settings.AUTH_ADMIN_ID,
            settings.AUTH_ADMIN_USERNAME,
            "admin",
            settings.AUTH_ADMIN_EMAIL,
            settings.AUTH_ADMIN_FULL_NAME,
            [settings.AUTH_ADMIN_PASSWORD, settings.AUTH_ADMIN_PASSWORD_ALT],
        ),
    ]

    store: Dict[str, AuthUserRecord] = {}
    for user_id, username, role, email, full_name, raw_passwords in specs:
        hashes = tuple(
            hash_password(pw)
            for pw in raw_passwords
            if isinstance(pw, str) and pw
        )
        store[username] = AuthUserRecord(
            id=user_id,
            username=username,
            role=role,  # type: ignore[arg-type]
            email=email,
            full_name=full_name,
            password_hashes=hashes,
        )
    return store


_user_store: Optional[Dict[str, AuthUserRecord]] = None


def get_user_store() -> Dict[str, AuthUserRecord]:
    global _user_store
    if _user_store is None:
        _user_store = build_user_store()
    return _user_store


def reset_user_store() -> None:
    """Rebuild the credential store (used by tests that tweak settings)."""
    global _user_store
    _user_store = build_user_store()


# Compute bcrypt hashes at startup, as required by T5.
get_user_store()


def authenticate_user(username: str, password: str) -> Optional[AuthUserRecord]:
    """Verify credentials against the bcrypt credential store."""
    if not username or not password:
        verify_password("", ())
        return None
    record = get_user_store().get(username)
    if record is None:
        verify_password(password, ())
        return None
    if not verify_password(password, record.password_hashes):
        return None
    return record


def get_token_ttl_seconds() -> int:
    try:
        minutes = int(settings.JWT_EXPIRE_MINUTES)
    except (TypeError, ValueError):
        minutes = 480
    return max(1, minutes) * 60


def create_access_token(user: AuthUserRecord | AuthPrincipal) -> Tuple[str, int]:
    """Sign an HS256 JWT and return ``(token, expires_in_seconds)``."""
    expires_in = get_token_ttl_seconds()
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": user.id,
        "uid": user.id,
        "username": user.username,
        "role": user.role,
        "email": user.email,
        "full_name": user.full_name,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM or "HS256")
    return token, expires_in


def decode_access_token(token: Optional[str]) -> Optional[AuthPrincipal]:
    """Validate a JWT signature/expiry and return the principal, or ``None``."""
    if not token or not isinstance(token, str):
        return None
    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token or token.count(".") != 2:
        return None
    try:
        claims = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM or "HS256"],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None
    except Exception:  # malformed/unexpected -> fail closed
        return None

    role = claims.get("role")
    if role not in ("reviewer", "admin"):
        return None
    username = claims.get("username") or claims.get("sub")
    if not username:
        return None
    return AuthPrincipal(
        id=str(claims.get("uid") or claims.get("sub")),
        username=str(username),
        role=role,  # type: ignore[arg-type]
        email=claims.get("email"),
        full_name=claims.get("full_name"),
    )


def extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    """Extract the token from an ``Authorization: Bearer <jwt>`` header value."""
    if not authorization or not isinstance(authorization, str):
        return None
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return credentials.strip()


_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1", "testserver", "0.0.0.0"}


def resolve_token(connection: HTTPConnection) -> Optional[str]:
    """Resolve a JWT from the Authorization header or the HttpOnly session cookie.

    Query-string credentials (``?token=...``) are deliberately ignored.
    """
    token = extract_bearer_token(connection.headers.get("authorization"))
    if token:
        return token
    return connection.cookies.get(settings.AUTH_SESSION_COOKIE or SESSION_COOKIE_NAME)


def resolve_principal(connection: HTTPConnection) -> Optional[AuthPrincipal]:
    """Validate the Bearer token, falling back to the HttpOnly session cookie."""
    candidates = [
        extract_bearer_token(connection.headers.get("authorization")),
        connection.cookies.get(settings.AUTH_SESSION_COOKIE or SESSION_COOKIE_NAME),
    ]
    for token in candidates:
        principal = decode_access_token(token)
        if principal is not None:
            return principal
    return None


def cookie_secure_flag(connection: HTTPConnection) -> bool:
    """``Secure`` cookie flag: explicit config wins, else auto-detect HTTPS/host."""
    configured = settings.AUTH_COOKIE_SECURE
    if configured is not None:
        return bool(configured)
    forwarded_proto = (connection.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if forwarded_proto == "https" or connection.url.scheme == "https":
        return True
    host = (connection.url.hostname or "").lower()
    return bool(host) and host not in _LOCAL_HOSTNAMES
