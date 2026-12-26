"""Atomic fixed-window authentication throttling across API workers.

The auth endpoint uses a fresh request session. Commit the throttle before
credential verification so a rejected login cannot roll back its counter.
No password, raw email, IP or token is stored in the bucket table.
"""
from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import logging
import math
import time

from fastapi import HTTPException, Request
from sqlalchemy import case, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security_policy import policy
from app.core.recovery_policy import recovery
from app.models.auth_rate_limit import AuthRateLimit

logger = logging.getLogger(__name__)
TABLE = AuthRateLimit.__table__


def client_identity(request: Request) -> str:
    # Only use the ASGI peer determined by the server/trusted proxy settings.
    # Do not parse user-supplied X-Forwarded-For headers here.
    try:
        address = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def bucket_key(scope: str, identifier: str, window: int, seconds: int) -> str:
    secret = settings.JWT_SECRET_KEY.get_secret_value().encode("utf-8")
    # Domain separation; the time window and scope are part of the digest.
    message = f"timesheet:auth-throttle:v1\0{scope}\0{window}\0{seconds}\0{identifier}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def consume(db: Session, scope: str, identifier: str, limit: int,
            seconds: int, *, now: float) -> int | None:
    """Increment one bucket atomically; return Retry-After seconds if denied."""
    window = math.floor(now / seconds)
    end = (window + 1) * seconds
    key = bucket_key(scope, identifier, window, seconds)
    expires_at = datetime.fromtimestamp(end, tz=timezone.utc).replace(tzinfo=None)
    values = {"bucket_key": key, "attempts": 1, "expires_at": expires_at}
    # Saturate at limit+1 to avoid overflow on repeated blocked requests.
    increment = case((TABLE.c.attempts < limit + 1, TABLE.c.attempts + 1),
                     else_=TABLE.c.attempts)
    dialect = db.get_bind().dialect.name
    if dialect == "mysql":
        statement = mysql_insert(TABLE).values(**values).on_duplicate_key_update(attempts=increment)
    elif dialect == "sqlite":
        statement = sqlite_insert(TABLE).values(**values).on_conflict_do_update(
            index_elements=[TABLE.c.bucket_key], set_={"attempts": increment},
        )
    else:
        raise RuntimeError("Unsupported authentication rate limiter database")
    db.execute(statement)
    # The upsert holds the row lock until the caller commits. Concurrent
    # workers cannot observe the same pre-increment attempt count.
    attempts = db.scalar(select(TABLE.c.attempts).where(TABLE.c.bucket_key == key).with_for_update())
    return max(1, math.ceil(end - now)) if attempts > limit else None


def enforce(db: Session, request: Request, action: str, *, email: str | None = None) -> None:
    now = time.time()
    peer = client_identity(request)
    if action == "login":
        buckets = (
            ("login-ip", peer, policy.login_ip_limit, policy.login_window_seconds),
            ("login-account", (email or "").casefold(), policy.login_account_limit, policy.login_window_seconds),
        )
    elif action == "register":
        buckets = (("register-ip", peer, policy.register_ip_limit, policy.register_window_seconds),)
    elif action == "refresh":
        buckets = (("refresh-ip", peer, policy.refresh_ip_limit, policy.refresh_window_seconds),)
    elif action == "forgot":
        buckets = (
            ("forgot-ip", peer, recovery.forgot_ip_limit, recovery.window_seconds),
            ("forgot-account", (email or "").casefold(), recovery.forgot_account_limit, recovery.window_seconds),
        )
    elif action == "reset":
        buckets = (("reset-ip", peer, recovery.reset_ip_limit, recovery.window_seconds),)
    elif action == "change":
        buckets = (
            ("change-ip", peer, recovery.change_ip_limit, recovery.window_seconds),
            ("change-account", email or "", recovery.change_account_limit, recovery.window_seconds),
        )
    else:
        raise ValueError("Unrecognized authentication action")
    # IP first: do not allocate arbitrary account buckets if the peer is
    # already over its quota. Every worker acquires scopes in this order.
    retry = None
    for scope, identifier, limit, seconds in buckets:
        retry = consume(db, scope, identifier, limit, seconds, now=now)
        if retry is not None:
            break
    db.commit()
    if retry is not None:
        logger.info("Authentication request throttled (action=%s)", action)
        raise HTTPException(429, "Too many authentication requests. Try again later.",
                            headers={"Retry-After": str(retry)})
