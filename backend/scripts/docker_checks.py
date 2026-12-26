"""Container startup, migration-head and readiness guards. No secrets in output."""
import argparse
import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def validate_config(role: str):
    from app.core.config import settings
    from app.core.security_policy import policy, validate_production, registration_enabled
    from app.core.recovery_policy import validate_recovery
    from app.core.notification_policy import validate_notifications

    expected_user = "timesheet_migrate" if role == "migrate" else "timesheet_app"
    if (
        settings.DB_HOST != "db" or int(settings.DB_PORT) != 3306
        or settings.DB_NAME != "timesheet_db" or settings.DB_USER != expected_user
        or settings.API_V1_PREFIX != "/api/v1"
        or settings.APP_ENV not in ("development", "production")
        or settings.DEBUG or registration_enabled()
    ):
        raise RuntimeError("Unexpected container application settings")
    origin = os.environ["SECURITY_PUBLIC_ORIGIN"]
    if policy.public_origin != origin or [str(x) for x in settings.CORS_ORIGINS] != [origin]:
        raise RuntimeError("Unexpected container public origin")
    if settings.APP_ENV == "development" and origin != "http://localhost:8080":
        raise RuntimeError("Local stack must use its loopback origin")
    validate_production()
    if role == "runtime":
        validate_recovery()
        validate_notifications()


def assert_schema_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from alembic.runtime.migration import MigrationContext
    from app.db.session import engine

    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    expected = scripts.get_heads()
    if len(expected) != 1 or scripts.get_revision("0005_notifications") is None:
        raise RuntimeError("Expected a single migration head including Phase 7.4")
    with engine.connect() as db:
        actual = MigrationContext.configure(db).get_current_heads()
    if set(actual) != set(expected):
        raise RuntimeError("Database schema is not at the image migration head")
    print(f"Database schema verified: {expected[0]}")


def health_check():
    origin = urlsplit(os.environ["SECURITY_PUBLIC_ORIGIN"])
    headers = {"Host": origin.netloc}
    if origin.scheme == "https":
        # Uvicorn trusts loopback for this internal-only probe, as well as Caddy.
        headers["X-Forwarded-Proto"] = "https"
    with urlopen(Request("http://127.0.0.1:8000/api/v1/ready", headers=headers), timeout=5) as response:
        if response.status != 200 or json.load(response).get("status") != "ready":
            raise RuntimeError("API is not ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["migrate", "runtime", "health"])
    action = parser.parse_args().action
    try:
        if action == "health":
            health_check()
            return
        validate_config(action)
        if action == "migrate":
            from alembic import command
            from alembic.config import Config
            command.upgrade(Config("alembic.ini"), "head")
        assert_schema_head()
    except Exception as exc:
        # Pydantic/SQLAlchemy error text may contain connection information.
        raise SystemExit(f"Container {action} check failed ({type(exc).__name__}). Check settings, grants and migration status.") from None


if __name__ == "__main__":
    main()
