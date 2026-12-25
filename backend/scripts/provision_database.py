"""Provision the local development schema using the Phase 1 .env password."""
from getpass import getpass
import re
import sys

import pymysql

from app.core.config import settings


def main() -> None:
    if (
        settings.APP_ENV != "development"
        or settings.DB_HOST != "127.0.0.1"
        or settings.DB_NAME != "timesheet_db"
        or settings.DB_USER != "timesheet_app"
    ):
        raise SystemExit("Provisioning is restricted to the Phase 1 local development configuration.")

    admin_user = input("MySQL administrator user [root]: ").strip() or "root"
    admin_password = getpass("MySQL administrator password: ")
    with pymysql.connect(
        host=settings.DB_HOST, port=settings.DB_PORT,
        user=admin_user, password=admin_password, charset="utf8mb4",
        connect_timeout=5, autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()[0]
            match = re.match(r"^(\d+)\.(\d+)\.(\d+)", version)
            if "mariadb" in version.lower() or not match or tuple(map(int, match.groups())) < (8, 0, 16):
                raise SystemExit("MySQL 8.0.16 or newer is required.")
            print("MySQL version:", version)
            cursor.execute(
                "CREATE DATABASE IF NOT EXISTS `timesheet_db` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            cursor.execute(
                "CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s",
                (settings.DB_USER, "127.0.0.1", settings.DB_PASSWORD.get_secret_value()),
            )
            cursor.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES "
                "ON `timesheet_db`.* TO %s@%s",
                (settings.DB_USER, "127.0.0.1"),
            )

    # This verifies the existing account too; no existing password is replaced.
    from app.db.session import engine
    from sqlalchemy import text
    with engine.connect() as connection:
        database, account = connection.execute(
            text("SELECT DATABASE(), CURRENT_USER()")
        ).one()
        print("Connected to:", database, "as", account)
    engine.dispose()
    print("Database provisioned. Run: python -m alembic upgrade head")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Avoid raw SQL or exception details that could contain credentials.
        print(
            f"Provisioning failed ({type(exc).__name__}). "
            "Check MySQL is running, admin privileges, existing app password and .env settings.",
            file=sys.stderr,
        )
        sys.exit(1)
