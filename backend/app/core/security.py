"""Single-user auth stub: username/password from settings, HS256 JWT bearer tokens.

Replace with real user accounts before multi-user use.
"""

import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings

ALGORITHM = "HS256"


def check_credentials(settings: Settings, username: str, password: str) -> bool:
    user_ok = secrets.compare_digest(username.encode(), settings.auth_username.encode())
    pass_ok = secrets.compare_digest(password.encode(), settings.auth_password.encode())
    return user_ok and pass_ok


def create_access_token(settings: Settings, subject: str) -> tuple[str, datetime]:
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.jwt_expiry_minutes)
    token = jwt.encode({"sub": subject, "exp": expires_at}, settings.jwt_secret, ALGORITHM)
    return token, expires_at


def decode_access_token(settings: Settings, token: str) -> str | None:
    """Return the subject, or None if the token is invalid or expired."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    return sub if isinstance(sub, str) else None
