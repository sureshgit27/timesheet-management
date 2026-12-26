"""Credential handling and signed JWTs; never store raw refresh tokens."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import jwt
from jwt.exceptions import InvalidTokenError as JWTError
from passlib.context import CryptContext

from app.core.config import settings

password_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)
ISSUER = "timesheet-management"
AUDIENCE = "timesheet-api"


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def hash_password(password: str) -> str:
    if not password or len(password.encode("utf-8")) > 72:
        raise ValueError("Password exceeds bcrypt input limits")
    return password_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if not password or len(password.encode("utf-8")) > 72:
        return False
    try:
        return password_context.verify(password, password_hash)
    except (ValueError, TypeError):
        return False


def token_digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def create_token(
    user_id: int, kind: str, *, family_id: str | None = None,
    csrf_token: str | None = None, auth_version: int = 0,
) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if kind == "access":
        duration = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    elif kind == "refresh" and family_id and csrf_token:
        duration = timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    else:
        raise ValueError("Invalid token configuration")
    expires = now + duration
    claims = {
        "sub": str(user_id), "type": kind, "jti": str(uuid4()),
        "iss": ISSUER, "aud": AUDIENCE, "ver": auth_version,
        "iat": int(now.timestamp()), "exp": int(expires.timestamp()),
    }
    if kind == "refresh":
        claims.update({"family_id": family_id, "csrf": csrf_token})
    encoded = jwt.encode(
        claims, settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )
    return encoded, expires.replace(tzinfo=None)


def decode_token(raw: str, expected_kind: str) -> dict:
    if not raw or len(raw) > 4096:
        raise JWTError("Invalid token")
    try:
        claims = jwt.decode(
            raw, settings.JWT_SECRET_KEY.get_secret_value(),
            algorithms=[settings.JWT_ALGORITHM], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
    except (TypeError, ValueError, OverflowError) as exc:
        # Malformed signed claims must not cause an HTTP 500.
        raise JWTError("Invalid token claims") from exc
    if type(claims["exp"]) is not int or type(claims["iat"]) is not int:
        raise JWTError("Invalid token timestamps")
    if claims.get("type") != expected_kind:
        raise JWTError("Wrong token type")
    try:
        subject = int(claims["sub"])
        if not 0 < subject <= 9223372036854775807:
            raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise JWTError("Invalid token subject") from exc
    if expected_kind == "refresh":
        if not isinstance(claims.get("family_id"), str) or not isinstance(claims.get("csrf"), str):
            raise JWTError("Invalid refresh claims")
    version = claims.get("ver", 0)  # Previously issued tokens belong to version zero.
    if type(version) is not int or not 0 <= version <= 9223372036854775807:
        raise JWTError("Invalid session version")
    claims["ver"] = version
    return claims
