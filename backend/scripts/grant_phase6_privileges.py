"""Grant only the extra database-scoped Phase 6 privileges locally."""
from getpass import getpass
import sys

import pymysql
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine


def main() -> None:
    if (
        settings.APP_ENV != "development"
        or engine.url.get_backend_name() != "mysql"
        or engine.url.host != "127.0.0.1"
        or engine.url.database != "timesheet_db"
        or engine.url.username != "timesheet_app"
    ):
        raise SystemExit("Grant helper is restricted to the local timesheet development database.")
    with engine.connect() as connection:
        account, server_id = connection.execute(
            text("SELECT CURRENT_USER(), @@server_uuid")
        ).one()
    user, separator, host = account.rpartition("@")
    if not separator or user != "timesheet_app" or host not in ("localhost", "127.0.0.1"):
        raise SystemExit("Unexpected authenticated application account; ask the DBA to grant privileges manually.")
    print(f"Local database account: {user}@{host}")
    print("This adds CREATE ROUTINE, ALTER ROUTINE, EXECUTE, CREATE VIEW, SHOW VIEW")
    print("on timesheet_db only. It changes no passwords or business records.")
    if input("Proceed? [y/N]: ").strip().lower() != "y":
        print("No privileges changed.")
        return
    administrator = input("MySQL administrator user [root]: ").strip() or "root"
    password = getpass("MySQL administrator password: ")
    with pymysql.connect(
        host="127.0.0.1", port=engine.url.port or 3306, user=administrator,
        password=password, charset="utf8mb4", autocommit=True, connect_timeout=5,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT @@server_uuid")
            if cursor.fetchone()[0] != server_id:
                raise SystemExit("Administrator connection is not on the application's MySQL server.")
            cursor.execute(
                "GRANT CREATE ROUTINE, ALTER ROUTINE, EXECUTE, CREATE VIEW, SHOW VIEW "
                "ON `timesheet_db`.* TO %s@%s", (user, host)
            )
    engine.dispose()
    print("Phase 6 privileges granted. Run python -m alembic upgrade head.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = exc.args[0] if isinstance(exc, pymysql.MySQLError) and exc.args else None
        print(f"Grant failed ({type(exc).__name__}, code={code if isinstance(code, int) else 'unknown'}). "
              "Check the administrator login and MySQL privileges.", file=sys.stderr)
        sys.exit(1)
