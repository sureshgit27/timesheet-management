"""Runtime security policy independent of the existing Phase 1 settings model.

Settings come from SECURITY_* process variables or backend/.env.security.
Never add these keys to the original .env, which may reject unknown fields.
"""
import re
from urllib.parse import urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import settings


class SecurityPolicy(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SECURITY_", env_file=".env.security", extra="ignore",
    )
    public_origin: str | None = None
    public_registration: bool | None = None
    login_account_limit: int = Field(default=10, ge=1, le=100)
    login_ip_limit: int = Field(default=40, ge=1, le=1000)
    login_window_seconds: int = Field(default=900, ge=60, le=3600)
    register_ip_limit: int = Field(default=5, ge=1, le=100)
    register_window_seconds: int = Field(default=3600, ge=60, le=86400)
    refresh_ip_limit: int = Field(default=120, ge=1, le=10000)
    refresh_window_seconds: int = Field(default=60, ge=30, le=3600)


policy = SecurityPolicy()


def registration_enabled(config=settings, rules=policy) -> bool:
    # Production employees are created by authorized administrators.
    if config.APP_ENV == "production":
        return False
    return rules.public_registration is not False


def https_host(origin: str | None) -> str:
    """Require a serialized HTTPS origin, not a URL with a path or wildcard."""
    if not origin:
        raise ValueError("A public HTTPS origin is required.")
    try:
        parsed = urlsplit(origin)
        host = parsed.hostname
        port = parsed.port
        if (
            parsed.scheme != "https" or not host or parsed.username is not None
            or parsed.password is not None or parsed.path or parsed.query
            or parsed.fragment or "*" in origin or any(c.isspace() for c in origin)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]|[a-z0-9]", host)
            or ".." in host or (port is not None and not 1 <= port <= 65535)
            or origin != f"https://{parsed.netloc}"
            or parsed.netloc != host + (f":{port}" if port is not None else "")
            or port == 443  # browsers omit the default HTTPS port in Origin
        ):
            raise ValueError
    except ValueError:
        raise ValueError("SECURITY_PUBLIC_ORIGIN must be an exact HTTPS origin with a DNS host or IPv4 address, no path.") from None
    return host


def validate_production(config=settings, rules=policy) -> str | None:
    """Fail startup rather than silently using insecure production settings."""
    if config.APP_ENV != "production":
        return None
    host = https_host(rules.public_origin)
    if config.DEBUG:
        raise ValueError("Production requires DEBUG=false.")
    if rules.public_registration is True:
        raise ValueError("Public registration is not permitted in production.")
    if any(str(origin) != rules.public_origin for origin in config.CORS_ORIGINS):
        raise ValueError("Production CORS origins must match SECURITY_PUBLIC_ORIGIN; use the same-origin frontend.")
    algorithm = str(config.JWT_ALGORITHM).upper()
    minimum = {"HS256": 32, "HS384": 48, "HS512": 64}.get(algorithm)
    secret = config.JWT_SECRET_KEY.get_secret_value()
    normalized = secret.casefold()
    if (
        minimum is None or len(secret.encode("utf-8")) < minimum
        or len(set(secret)) < 12
        or any(marker in normalized for marker in (
            "changeme", "change-me", "replace-me", "replace_this", "your-secret",
            "your_secret", "example-secret", "development-secret",
        ))
    ):
        raise ValueError("Production JWT requires a strong unique secret and supported HMAC algorithm.")
    if not 1 <= config.ACCESS_TOKEN_EXPIRE_MINUTES <= 30:
        raise ValueError("Production access token expiry must be 1–30 minutes.")
    if not 1 <= config.REFRESH_TOKEN_EXPIRE_DAYS <= 30:
        raise ValueError("Production refresh token expiry must be 1–30 days.")
    return host
