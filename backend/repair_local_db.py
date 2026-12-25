from getpass import getpass

import pymysql

from app.core.config import settings


if (
    settings.APP_ENV != "development"
    or settings.DB_HOST != "127.0.0.1"
    or settings.DB_NAME != "timesheet_db"
    or settings.DB_USER != "timesheet_app"
):
    raise SystemExit("Unexpected development configuration.")

root_password = getpass("MySQL root password: ")
app_password = settings.DB_PASSWORD.get_secret_value()

connection = pymysql.connect(
    host=settings.DB_HOST,
    port=settings.DB_PORT,
    user="root",
    password=root_password,
    autocommit=True,
    connect_timeout=5,
)

try:
    with connection.cursor() as cursor:

        cursor.execute(
            "CREATE DATABASE IF NOT EXISTS timesheet_db "
            "CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_0900_ai_ci"
        )

        for host in ("localhost", "127.0.0.1"):

            cursor.execute(
                "CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s",
                ("timesheet_app", host, app_password),
            )

            cursor.execute(
                "ALTER USER %s@%s IDENTIFIED BY %s",
                ("timesheet_app", host, app_password),
            )

            cursor.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE, "
                "CREATE, ALTER, DROP, INDEX, REFERENCES "
                "ON timesheet_db.* TO %s@%s",
                ("timesheet_app", host),
            )

            print(f"Account configured: timesheet_app@{host}")

finally:
    connection.close()

print("Database configuration completed successfully.")
