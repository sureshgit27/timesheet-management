"""Phase 6: scoped MySQL reporting routines and range indexes.

Revision ID: 0002_advanced_reporting
Revises: 0001_timesheet_schema

Online MySQL 8.0.16+ migration; no business rows are modified.
"""
from alembic import context, op
from sqlalchemy import text

revision = "0002_advanced_reporting"
down_revision = "0001_timesheet_schema"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_timesheets_week_status", ("week_start", "status")),
    ("ix_timesheets_approver_week_status", ("approver_id", "week_start", "status")),
)
VIEW = "vw_ts_approved_entries"
PROCEDURES = (
    "sp_ts_report_summary",
    "sp_ts_approved_csv",
    "sp_ts_project_hours",
)

# No user-supplied interpolation. Actor ID is derived from the authenticated
# user, never accepted as a report query parameter. The current DB role is
# checked independently; unknown/inactive actors fail closed.
VALIDATE = """
    DECLARE v_role VARCHAR(16) DEFAULT NULL;
    IF p_actor_id IS NULL OR p_from_week IS NULL OR p_to_week IS NULL
       OR YEAR(p_from_week) < 1000 OR p_to_week > '9999-12-25'
       OR WEEKDAY(p_from_week) <> 0 OR WEEKDAY(p_to_week) <> 0
       OR p_to_week < p_from_week OR DATEDIFF(p_to_week, p_from_week) > 364 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid reporting parameters';
    END IF;
    SELECT MAX(CAST(u.role AS CHAR)) INTO v_role
      FROM users AS u WHERE u.id = p_actor_id AND u.is_active = 1;
    IF v_role IS NULL OR v_role NOT IN ('admin', 'manager', 'employee') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid reporting actor';
    END IF;
"""

# Match the existing timesheet scope: manager sees the frozen approver ID,
# not all entries in projects currently managed by that manager.
SCOPE = """
    (v_role = 'admin'
      OR (v_role = 'employee' AND s.employee_id = p_actor_id)
      OR (v_role = 'manager' AND s.approver_id = p_actor_id))
    AND s.week_start BETWEEN p_from_week AND p_to_week
"""

CREATE_VIEW = """
CREATE SQL SECURITY INVOKER VIEW vw_ts_approved_entries AS
SELECT s.id AS sheet_id, s.week_start, s.employee_id, s.approver_id,
       u.full_name AS employee_name, p.code AS project_code,
       p.name AS project_name, t.name AS task_name, e.id AS entry_id,
       e.day_index, e.hours, e.is_billable, e.notes
FROM timesheets AS s
JOIN timesheet_entries AS e ON e.timesheet_id = s.id
JOIN users AS u ON u.id = s.employee_id
JOIN projects AS p ON p.id = e.project_id
JOIN tasks AS t ON t.id = e.task_id AND t.project_id = e.project_id
WHERE s.status = 'approved'
"""

CREATE_SUMMARY = """
CREATE PROCEDURE sp_ts_report_summary(
    IN p_actor_id BIGINT, IN p_from_week DATE, IN p_to_week DATE
)
READS SQL DATA SQL SECURITY INVOKER
BEGIN
""" + VALIDATE + """
    SELECT s.status, COUNT(DISTINCT s.id) AS sheet_count,
           COALESCE(SUM(e.hours), 0) AS total_hours,
           COALESCE(SUM(CASE WHEN e.is_billable = 1 THEN e.hours ELSE 0 END), 0)
             AS billable_hours
    FROM timesheets AS s
    LEFT JOIN timesheet_entries AS e ON e.timesheet_id = s.id
    WHERE """ + SCOPE + """
    GROUP BY s.status;
END
"""

CREATE_CSV = """
CREATE PROCEDURE sp_ts_approved_csv(
    IN p_actor_id BIGINT, IN p_from_week DATE, IN p_to_week DATE, IN p_limit INT
)
READS SQL DATA SQL SECURITY INVOKER
BEGIN
""" + VALIDATE + """
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 10001 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid export limit';
    END IF;
    SELECT s.sheet_id, s.week_start, s.employee_id, s.employee_name,
           s.project_code, s.project_name, s.task_name,
           s.day_index, s.hours, s.is_billable, s.notes
    FROM vw_ts_approved_entries AS s
    WHERE """ + SCOPE + """
    ORDER BY s.week_start, s.sheet_id, s.day_index, s.entry_id
    LIMIT p_limit;
END
"""

CREATE_PROJECTS = """
CREATE PROCEDURE sp_ts_project_hours(
    IN p_actor_id BIGINT, IN p_from_week DATE, IN p_to_week DATE, IN p_limit INT
)
READS SQL DATA SQL SECURITY INVOKER
BEGIN
""" + VALIDATE + """
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 2001 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid project report limit';
    END IF;
    SELECT p.id AS project_id, p.code AS project_code, p.name AS project_name,
           SUM(e.hours) AS total_hours,
           SUM(CASE WHEN e.is_billable = 1 THEN e.hours ELSE 0 END) AS billable_hours,
           SUM(CASE WHEN s.status = 'approved' THEN e.hours ELSE 0 END) AS approved_hours
    FROM timesheets AS s
    JOIN timesheet_entries AS e ON e.timesheet_id = s.id
    JOIN projects AS p ON p.id = e.project_id
    WHERE """ + SCOPE + """
    GROUP BY p.id, p.code, p.name
    ORDER BY p.code, p.id
    LIMIT p_limit;
END
"""


def _connection():
    if context.is_offline_mode():
        raise RuntimeError("Phase 6 requires online Alembic execution on MySQL.")
    connection = op.get_bind()
    version = connection.dialect.server_version_info
    if (connection.dialect.name != "mysql"
            or getattr(connection.dialect, "is_mariadb", False)
            or not version or version < (8, 0, 16)):
        raise RuntimeError("Phase 6 requires MySQL 8.0.16 or newer.")
    return connection


def _preflight(connection):
    # Refuse to overwrite an existing object (including a partial prior run).
    views = set(connection.execute(text(
        "SELECT TABLE_NAME FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :name"
    ), {"name": VIEW}).scalars())
    routines = set(connection.execute(text(
        "SELECT ROUTINE_NAME FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA = DATABASE()"
    )).scalars())
    indexes = set(connection.execute(text(
        "SELECT INDEX_NAME FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'timesheets'"
    )).scalars())
    if views or routines.intersection(PROCEDURES) or indexes.intersection(
        name for name, _ in INDEXES
    ):
        raise RuntimeError("Phase 6 object already exists; inspect the migration state before retrying.")


def upgrade():
    connection = _connection()
    _preflight(connection)
    # MySQL DDL implicitly commits, so track completed operations for
    # best-effort cleanup. Never drop names we have not created.
    cleanup = []
    try:
        for name, columns in INDEXES:
            op.create_index(name, "timesheets", list(columns))
            cleanup.append(f"DROP INDEX `{name}` ON `timesheets`")
        connection.exec_driver_sql(CREATE_VIEW)
        cleanup.append(f"DROP VIEW `{VIEW}`")
        for name, sql in zip(PROCEDURES, (CREATE_SUMMARY, CREATE_CSV, CREATE_PROJECTS)):
            connection.exec_driver_sql(sql)
            cleanup.append(f"DROP PROCEDURE `{name}`")
    except Exception:
        cleanup_failed = False
        for sql in reversed(cleanup):
            try:
                connection.exec_driver_sql(sql)
            except Exception:
                cleanup_failed = True
        if cleanup_failed:
            raise RuntimeError(
                "Phase 6 migration failed and DDL cleanup was incomplete; inspect database objects."
            ) from None
        raise


def downgrade():
    connection = _connection()
    for name in reversed(PROCEDURES):
        connection.exec_driver_sql(f"DROP PROCEDURE `{name}`")
    connection.exec_driver_sql(f"DROP VIEW `{VIEW}`")
    for name, _ in reversed(INDEXES):
        op.drop_index(name, table_name="timesheets")
