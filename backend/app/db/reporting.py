"""Parameter-bound procedure calls on the current SQLAlchemy session connection."""
import logging

from fastapi import HTTPException
from pymysql import MySQLError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

STATEMENTS = {
    "summary": "CALL sp_ts_report_summary(%s, %s, %s)",
    "approved_csv": "CALL sp_ts_approved_csv(%s, %s, %s, %s)",
    "projects": "CALL sp_ts_project_hours(%s, %s, %s, %s)",
}


def uses_mysql(db: Session) -> bool:
    name = db.get_bind().dialect.name
    if name == "mysql":
        return True
    if name == "sqlite":
        # Existing isolated regression fixtures use SQLite. Never fall back
        # to ORM queries after a real MySQL procedure error.
        return False
    raise RuntimeError("Unsupported reporting database dialect")


def call_report(db: Session, name: str, parameters: tuple) -> list[tuple]:
    """Consume all CALL result sets (including MySQL's trailing empty set).

    No new connection or commit: this participates in the request's existing
    transaction, including the integration test fixture's outer rollback.
    """
    statement = STATEMENTS[name]
    connection = db.connection()
    try:
        with connection.connection.cursor() as cursor:
            cursor.execute(statement, parameters)
            if cursor.description is None:
                raise RuntimeError("Reporting procedure did not return a result set")
            rows = list(cursor.fetchall())
            unexpected = False
            while cursor.nextset():
                if cursor.description is not None:
                    cursor.fetchall()
                    unexpected = True
            if unexpected:
                raise RuntimeError("Unexpected additional reporting result set")
        return rows
    except MySQLError as exc:
        code = exc.args[0] if exc.args else None
        # A lost connection must never remain in SQLAlchemy's pool.
        if code in (2006, 2013, 2014, 2055):
            connection.invalidate()
        logger.warning("Stored reporting procedure failed (%s, code=%s)", name,
                       code if isinstance(code, int) else "unknown")
        raise HTTPException(503, "Database reporting temporarily unavailable") from None
