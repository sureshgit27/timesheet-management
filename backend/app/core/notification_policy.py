"""Workflow email is separately opt-in; in-app notices always work."""
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import EmailStr, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import settings
from app.core.security_policy import https_host, policy


class NotificationPolicy(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOTIFICATION_", env_file=".env.notifications", extra="ignore")
    delivery: Literal["disabled", "local", "smtp"] = "disabled"
    public_origin: str = "http://localhost:5173"
    outbox_directory: Path = Path.home() / ".timesheet-notification-outbox"
    max_attempts: int = Field(default=5, ge=1, le=10)
    lease_seconds: int = Field(default=300, ge=120, le=3600)
    base_retry_seconds: int = Field(default=30, ge=5, le=600)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_sender: EmailStr | None = None
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")

    @field_validator("smtp_port")
    @classmethod
    def tls_ports_only(cls, value: int) -> int:
        if value not in (465, 587):
            raise ValueError("SMTP requires port 465 or 587")
        return value


notification_policy = NotificationPolicy()


def validate_notifications(config=settings, rules=notification_policy, security=policy):
    if rules.delivery == "disabled":
        return
    if rules.delivery == "local":
        if config.APP_ENV not in ("development", "testing"):
            raise ValueError("Local notification email is restricted to development/testing.")
        origin = urlsplit(rules.public_origin)
        if (origin.scheme != "http" or origin.hostname not in ("localhost", "127.0.0.1")
                or origin.username is not None or origin.password is not None
                or origin.path or origin.query or origin.fragment
                or rules.public_origin != f"http://{origin.netloc}"
                or origin.netloc != origin.hostname + (f":{origin.port}" if origin.port else "")):
            raise ValueError("Local notification email requires an exact loopback HTTP origin.")
        directory = rules.outbox_directory
        if not directory.is_absolute() or directory.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
            raise ValueError("Local notification outbox must be outside the repository.")
        return
    https_host(rules.public_origin)
    if config.APP_ENV == "production" and rules.public_origin != security.public_origin:
        raise ValueError("Notification origin must match SECURITY_PUBLIC_ORIGIN.")
    if not rules.smtp_host.strip() or not rules.smtp_sender:
        raise ValueError("SMTP host and sender are required for notification email.")
    if bool(rules.smtp_username) != bool(rules.smtp_password.get_secret_value()):
        raise ValueError("Configure both SMTP username and password or neither.")
