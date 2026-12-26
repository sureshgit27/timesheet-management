"""Verify the disposable integration database is at the real Alembic head."""
import os
from pathlib import Path
import sys

# Invoked from backend; Python puts script's directory, not CWD, first.
sys.path.insert(0, str(Path.cwd()))

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from app.core.config import settings
from app.db.session import engine

if os.getenv("GITHUB_ACTIONS") != "true" or settings.APP_ENV != "testing" or (
    settings.DB_HOST != "127.0.0.1" or settings.DB_NAME != "timesheet_db"
):
    raise SystemExit("Refusing to inspect a non-CI database.")

with engine.connect() as connection:
    current = set(MigrationContext.configure(connection).get_current_heads())
    expected = set(ScriptDirectory.from_config(Config("alembic.ini")).get_heads())
    if not expected or current != expected:
        raise SystemExit("Alembic database is not at the checkout's head.")
    inspector = inspect(connection)
    required_tables = {"alembic_version", "approval_events", "audit_logs", "auth_rate_limits",
        "clients", "notification_email_jobs", "notifications", "password_reset_tokens",
        "project_assignments", "projects", "refresh_tokens", "tasks", "timesheet_entries", "timesheets", "users"}
    if not required_tables <= set(inspector.get_table_names()):
        raise SystemExit("Required tables missing.")
    if "vw_ts_approved_entries" not in inspector.get_view_names():
        raise SystemExit("Approved timesheet view missing.")
    procedures = set(connection.execute(text(
        "SELECT ROUTINE_NAME FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA=DATABASE() AND ROUTINE_TYPE='PROCEDURE'"
    )).scalars())
    if not {"sp_ts_report_summary", "sp_ts_approved_csv", "sp_ts_project_hours"} <= procedures:
        raise SystemExit("Reporting procedures missing.")
print("CI schema head verified:", ", ".join(sorted(current)))
