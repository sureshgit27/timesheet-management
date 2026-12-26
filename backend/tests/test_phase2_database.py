"""Phase 2 database contract tests.

Default: isolated SQLite in-memory schema, including FK/check enforcement.
RUN_DB_TESTS=1: run the same tests against the migrated local MySQL schema.
MySQL tests insert unique records and roll back the outer transaction.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
import importlib.util
import io
import os
from pathlib import Path
from uuid import uuid4
from sqlalchemy.exc import IntegrityError, OperationalError

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, configure_mappers

from app.db.base import Base
from app.models import (
    ApprovalAction, ApprovalEvent, AuditLog, Client, Project, ProjectAssignment,
    RefreshToken, Task, Timesheet, TimesheetEntry, TimesheetStatus, User, UserRole,
)


MODEL_TABLES = {
    "users", "clients", "projects", "tasks", "project_assignments",
    "timesheets", "timesheet_entries", "approval_events", "refresh_tokens", "audit_logs",
}
MYSQL_TESTS = os.environ.get("RUN_DB_TESTS") == "1"
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "0001_timesheet_schema.py"
)


def get_migration():
    spec = importlib.util.spec_from_file_location("schema_revision", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def test_engine():
    if MYSQL_TESTS:
        from app.core.config import settings
        from app.db.session import engine

        if (
            settings.APP_ENV not in ("development", "testing")
            or settings.DB_HOST != "127.0.0.1"
            or settings.DB_NAME != "timesheet_db"
        ):
            pytest.fail("MySQL integration tests require the local development database.")
        yield engine
        engine.dispose()
        return

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def configure_sqlite(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        # The production check uses the deterministic MySQL WEEKDAY function.
        dbapi_connection.create_function(
            "WEEKDAY", 1,
            lambda value: date.fromisoformat(value).weekday() if value else None,
            deterministic=True,
        )
        # sqlite3 legacy mode must not create a detached SAVEPOINT.
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin_sqlite(connection):
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(test_engine):
    with test_engine.connect() as connection:
        outer = connection.begin()
        session = Session(
            bind=connection, expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            session.close()
            outer.rollback()


@pytest.fixture
def data(db):
    suffix = uuid4().hex[:16]
    manager = User(
        full_name="Phase 2 test manager",
        email=f"manager-{suffix}@example.invalid",
        password_hash="non-authentic-test-hash",
        role=UserRole.MANAGER,
    )
    employee = User(
        full_name="Phase 2 test employee",
        email=f"employee-{suffix}@example.invalid",
        password_hash="non-authentic-test-hash",
        manager=manager,
    )
    other = User(
        full_name="Phase 2 test unassigned employee",
        email=f"other-{suffix}@example.invalid",
        password_hash="non-authentic-test-hash",
        manager=manager,
    )
    client = Client(name=f"Phase 2 client {suffix}")
    db.add_all([manager, employee, other, client])
    db.flush()

    project = Project(
        code=f"TEST-{suffix}", name="Test billable project",
        client_id=client.id, manager_id=manager.id,
        hourly_rate=Decimal("1250.00"), is_billable=True,
    )
    another_project = Project(
        code=f"OTHER-{suffix}", name="Test internal project",
        manager_id=manager.id, is_billable=False,
    )
    db.add_all([project, another_project])
    db.flush()
    task = Task(project_id=project.id, name="Development")
    wrong_task = Task(project_id=another_project.id, name="Meeting")
    assignment = ProjectAssignment(project_id=project.id, employee_id=employee.id)
    # Assign the employee to both projects, making the wrong-task test
    # specifically exercise the task/project FK rather than assignment FK.
    assignment2 = ProjectAssignment(project_id=another_project.id, employee_id=employee.id)
    sheet = Timesheet(employee_id=employee.id, week_start=date(2026, 1, 5))
    other_sheet = Timesheet(employee_id=other.id, week_start=date(2026, 1, 5))
    db.add_all([task, wrong_task, assignment, assignment2, sheet, other_sheet])
    db.flush()
    return {
        "manager": manager, "employee": employee, "other": other,
        "client": client, "project": project, "another_project": another_project,
        "task": task, "wrong_task": wrong_task, "assignment": assignment,
        "sheet": sheet, "other_sheet": other_sheet,
    }


def entry(data, **overrides):
    fields = {
        "timesheet_id": data["sheet"].id,
        "employee_id": data["employee"].id,
        "project_id": data["project"].id,
        "task_id": data["task"].id,
        "day_index": 0,
        "hours": Decimal("7.50"),
        "notes": "Implementation and testing",
        "is_billable": True,
        "hourly_rate": Decimal("1250.00"),
    }
    fields.update(overrides)
    return TimesheetEntry(**fields)


def rejected_insert(db, obj):
    with pytest.raises(
        (IntegrityError, OperationalError)
    ) as exc_info:
        with db.begin_nested():
            db.add(obj)
            db.flush()

    if isinstance(exc_info.value, OperationalError):
        assert exc_info.value.orig.args[0] == 3819, (
            "Unexpected MySQL operational error"
        )
def test_metadata_and_mapper_configuration():
    configure_mappers()
    assert set(Base.metadata.tables) == MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens", "notifications", "notification_email_jobs"}


def test_migration_mysql_ddl():
    migration = get_migration()
    output = io.StringIO()
    ctx = MigrationContext.configure(
        dialect=mysql.dialect(),
        opts={"as_sql": True, "output_buffer": output},
    )
    with Operations.context(ctx):
        migration.upgrade()
    ddl = output.getvalue()
    for table in MODEL_TABLES:
        assert f"CREATE TABLE {table} " in ddl
    assert ddl.count("ENGINE=InnoDB") == 10
    assert "WEEKDAY(week_start) = 0" in ddl
    assert "FOREIGN KEY(task_id, project_id)" in ddl
    assert "FOREIGN KEY(project_id, employee_id)" in ddl
    assert "FOREIGN KEY(timesheet_id, employee_id)" in ddl


def test_migration_roundtrip_sqlite():
    """Exercise the revision itself on a disposable database, not metadata.create_all."""
    migration = get_migration()
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.connection.driver_connection.create_function(
                "WEEKDAY", 1, lambda value: date.fromisoformat(value).weekday(),
                deterministic=True,
            )
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                assert set(inspect(connection).get_table_names()) == MODEL_TABLES
                migration.downgrade()
                assert inspect(connection).get_table_names() == []
    finally:
        engine.dispose()


def test_schema_tables(test_engine):
    assert MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens", "notifications", "notification_email_jobs"} <= set(inspect(test_engine).get_table_names())


def test_user_defaults(data):
    assert data["employee"].role == UserRole.EMPLOYEE
    assert data["employee"].is_active is True
    assert data["employee"].manager_id == data["manager"].id


def test_duplicate_email(db, data):
    rejected_insert(db, User(
        full_name="Duplicate", email=data["employee"].email,
        password_hash="non-authentic-test-hash",
    ))


def test_duplicate_project_code(db, data):
    rejected_insert(db, Project(
        code=data["project"].code, name="Duplicate",
        manager_id=data["manager"].id,
    ))


def test_negative_rate(db, data):
    rejected_insert(db, Project(
        code=f"BAD-{uuid4().hex[:16]}", name="Invalid rate",
        manager_id=data["manager"].id, hourly_rate=Decimal("-1.00"),
    ))


def test_duplicate_task(db, data):
    rejected_insert(db, Task(project_id=data["project"].id, name=data["task"].name))


def test_duplicate_assignment(db, data):
    # Core insert avoids ORM identity-map conflict warning on duplicate PK.
    from sqlalchemy import insert
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.execute(insert(ProjectAssignment).values(
                project_id=data["project"].id,
                employee_id=data["employee"].id,
            ))


def test_timesheet_defaults(data):
    assert data["sheet"].status == TimesheetStatus.DRAFT
    assert data["sheet"].submitted_at is None


def test_duplicate_week(db, data):
    rejected_insert(db, Timesheet(
        employee_id=data["employee"].id, week_start=data["sheet"].week_start,
    ))


def test_week_must_start_monday(db, data):
    rejected_insert(db, Timesheet(
        employee_id=data["employee"].id, week_start=date(2026, 1, 6),
    ))


def test_submitted_requires_timestamp(db, data):
    rejected_insert(db, Timesheet(
        employee_id=data["employee"].id, week_start=date(2026, 1, 12),
        status=TimesheetStatus.SUBMITTED,
    ))


def test_entry_decimal_and_snapshots(db, data):
    obj = entry(data)
    db.add(obj)
    db.flush()
    db.refresh(obj)
    assert obj.hours == Decimal("7.50")
    assert obj.hourly_rate == Decimal("1250.00")
    assert obj.is_billable
    assert obj.task.id == data["task"].id
    assert obj.timesheet.id == data["sheet"].id
    data["project"].hourly_rate = Decimal("1500.00")
    db.flush()
    db.refresh(obj)
    assert obj.hourly_rate == Decimal("1250.00")


@pytest.mark.parametrize("hours", ["0.00", "-1.00", "24.01"])
def test_invalid_hours(db, data, hours):
    rejected_insert(db, entry(data, hours=Decimal(hours)))


def test_accept_twenty_four_hours(db, data):
    obj = entry(data, hours=Decimal("24.00"), day_index=6)
    db.add(obj)
    db.flush()
    assert obj.id is not None


@pytest.mark.parametrize("day_index", [-1, 7])
def test_invalid_day(db, data, day_index):
    rejected_insert(db, entry(data, day_index=day_index))


def test_duplicate_entry(db, data):
    db.add(entry(data))
    db.flush()
    rejected_insert(db, entry(data))


def test_wrong_project_task(db, data):
    rejected_insert(db, entry(data, task_id=data["wrong_task"].id))


def test_wrong_timesheet_owner(db, data):
    rejected_insert(db, entry(data, timesheet_id=data["other_sheet"].id))


def test_unassigned_employee(db, data):
    rejected_insert(db, entry(
        data, timesheet_id=data["other_sheet"].id, employee_id=data["other"].id,
    ))


@pytest.mark.parametrize("comment", [None, "", "   "])
def test_rejection_requires_comment(db, data, comment):
    rejected_insert(db, ApprovalEvent(
        timesheet_id=data["sheet"].id, actor_id=data["manager"].id,
        action=ApprovalAction.REJECTED, comment=comment,
    ))


def test_approval_events_and_status_dates(db, data):
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    sheet = data["sheet"]
    sheet.status = TimesheetStatus.SUBMITTED
    sheet.approver_id = data["manager"].id
    sheet.submitted_at = now
    db.add(ApprovalEvent(
        timesheet_id=sheet.id, actor_id=data["employee"].id,
        action=ApprovalAction.SUBMITTED,
    ))
    db.flush()
    sheet.status = TimesheetStatus.REJECTED
    sheet.reviewed_at = now
    db.add(ApprovalEvent(
        timesheet_id=sheet.id, actor_id=data["manager"].id,
        action=ApprovalAction.REJECTED, comment="Please update notes.",
    ))
    db.flush()
    actions = db.scalars(select(ApprovalEvent.action).where(
        ApprovalEvent.timesheet_id == sheet.id
    ).order_by(ApprovalEvent.id)).all()
    assert actions == [ApprovalAction.SUBMITTED, ApprovalAction.REJECTED]


def test_referenced_assignment_cannot_be_deleted(db, data):
    db.add(entry(data))
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.delete(data["assignment"])
            db.flush()


def test_refresh_token_and_audit(db, data):
    from hashlib import sha256
    from datetime import timedelta

    digest = sha256(uuid4().bytes).hexdigest()
    expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
    token = RefreshToken(
        user_id=data["employee"].id, token_hash=digest,
        family_id=str(uuid4()), expires_at=expires_at,
    )
    audit = AuditLog(
        actor_id=data["manager"].id, action="project.created",
        entity_type="project", entity_id=data["project"].id,
        details={"source": "phase2-test"},
    )
    db.add_all([token, audit])
    db.flush()
    assert token.id is not None
    assert audit.id is not None
    rejected_insert(db, RefreshToken(
        user_id=data["employee"].id, token_hash=digest,
        family_id=str(uuid4()), expires_at=expires_at,
    ))
