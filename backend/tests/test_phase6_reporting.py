"""Phase 6 API and driver behavior; MySQL mode exercises actual stored procedures."""
from datetime import date
from decimal import Decimal
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pymysql import MySQLError
from sqlalchemy import text
from sqlalchemy.orm import Session

if __package__:
    from .test_phase3_api import (
        system, hashed_password, request, assert_status, create_sheet, data_entry, save, submit,
    )
else:
    from test_phase3_api import (
        system, hashed_password, request, assert_status, create_sheet, data_entry, save, submit,
    )

from app.db.reporting import call_report, uses_mysql
from app.models import User
from app.services import reports

WEEK = "2096-01-02"
NEXT = "2096-01-09"
PARAMS = {"from_week": WEEK, "to_week": NEXT}
MYSQL = os.environ.get("RUN_API_DB_TESTS") == "1"


def approve(system, employee="employee", manager="manager", other=False):
    ids = system[1]
    sheet = create_sheet(system, employee, WEEK)
    entry = data_entry(system, project=ids["project2"] if other else ids["project"],
                       task=ids["wrong_task"] if other else ids["task"], hours="7.50")
    assert_status(save(system, sheet, [entry], employee), 200)
    assert_status(submit(system, sheet, employee), 200)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", manager, json={}), 200)
    return sheet


def project_rows(system, role, params=PARAMS):
    response = request(system, "GET", "/reports/projects", role, params=params)
    assert response.headers["cache-control"] == "no-store"
    return assert_status(response, 200)["items"]


def test_project_report_requires_auth(system):
    assert_status(request(system, "GET", "/reports/projects", params=PARAMS), 401)


@pytest.mark.parametrize("params", [
    {"from_week": "2096-01-03", "to_week": NEXT},
    {"from_week": NEXT, "to_week": WEEK},
    {"from_week": "2096-01-02", "to_week": "2097-02-04"},
    {"from_week": WEEK},
])
def test_project_report_invalid_ranges(system, params):
    assert_status(request(system, "GET", "/reports/projects", "employee", params=params), 422)


def test_empty_project_report(system):
    assert project_rows(system, "employee") == []


def test_project_scope_totals_and_snapshots(system):
    approve(system)
    approve(system, "other", "other_manager", other=True)
    draft = create_sheet(system, "employee", NEXT)
    assert_status(save(system, draft, [data_entry(system, hours="2.25")]), 200)
    ids = system[1]
    # Changing the catalog's current billable flag must not rewrite history.
    assert_status(request(system, "PATCH", f"/projects/{ids['project']}", "admin",
                          json={"is_billable": False}), 200)
    personal = project_rows(system, "employee")
    assert len(personal) == 1
    assert personal[0]["project_id"] == ids["project"]
    assert Decimal(personal[0]["total_hours"]) == Decimal("9.75")
    assert Decimal(personal[0]["billable_hours"]) == Decimal("9.75")
    assert Decimal(personal[0]["approved_hours"]) == Decimal("7.50")
    assert Decimal(personal[0]["non_billable_hours"]) == 0
    manager = project_rows(system, "manager")
    assert len(manager) == 1 and Decimal(manager[0]["total_hours"]) == Decimal("7.50")
    other = project_rows(system, "other_manager")
    assert len(other) == 1 and other[0]["project_id"] == ids["project2"]
    assert Decimal(other[0]["non_billable_hours"]) == Decimal("7.50")
    admin = project_rows(system, "admin")
    assert {ids["project"], ids["project2"]} <= {row["project_id"] for row in admin}
    assert all("hourly_rate" not in row and "employee_id" not in row for row in admin)


def test_project_report_limit(system, monkeypatch):
    approve(system)
    monkeypatch.setattr(reports, "MAX_PROJECTS", 0)
    assert_status(request(system, "GET", "/reports/projects", "employee", params=PARAMS), 413)


def test_draft_without_entries_is_not_a_project_row(system):
    create_sheet(system, "employee", WEEK)
    assert project_rows(system, "employee") == []


def test_project_end_week_inclusive(system):
    sheet = create_sheet(system, "employee", NEXT)
    assert_status(save(system, sheet, [data_entry(system, hours="7.25")]), 200)
    assert len(project_rows(system, "employee")) == 1
    assert project_rows(system, "employee", {"from_week": WEEK, "to_week": WEEK}) == []


def mock_db():
    db = MagicMock()
    connection = db.connection.return_value
    cursor = connection.connection.cursor.return_value.__enter__.return_value
    return db, connection, cursor


def test_call_parameters_and_trailing_set_drained():
    db, connection, cursor = mock_db()
    cursor.description = ("status",)
    cursor.fetchall.return_value = [("draft", 1, Decimal("7.5"), Decimal("7.5"))]
    def nextset():
        cursor.description = None
        return True if cursor.nextset.call_count == 1 else None
    cursor.nextset.side_effect = nextset
    params = (47, date(2096, 1, 2), date(2096, 1, 9))
    assert call_report(db, "summary", params)[0][0] == "draft"
    cursor.execute.assert_called_once_with("CALL sp_ts_report_summary(%s, %s, %s)", params)
    assert cursor.nextset.call_count == 2
    db.commit.assert_not_called()
    connection.invalidate.assert_not_called()


def test_call_disallows_unknown_routine_names():
    db, _, _ = mock_db()
    with pytest.raises(KeyError):
        call_report(db, "unlisted", ())
    db.connection.assert_not_called()


def test_call_rejects_extra_data_result_set():
    db, _, cursor = mock_db()
    cursor.description = ("status",)
    cursor.fetchall.return_value = []
    cursor.nextset.side_effect = [True, None]
    with pytest.raises(RuntimeError, match="additional"):
        call_report(db, "summary", (1, WEEK, NEXT))
    assert cursor.nextset.call_count == 2


def test_no_silent_fallback_after_mysql_error():
    db, connection, cursor = mock_db()
    cursor.execute.side_effect = MySQLError(1305, "sensitive DB error")
    with pytest.raises(HTTPException) as exc:
        call_report(db, "summary", (1, WEEK, NEXT))
    assert exc.value.status_code == 503
    assert "sensitive" not in exc.value.detail
    connection.invalidate.assert_not_called()


def test_connection_loss_invalidates_pool_connection():
    db, connection, cursor = mock_db()
    cursor.execute.side_effect = MySQLError(2013, "lost connection")
    with pytest.raises(HTTPException):
        call_report(db, "summary", (1, WEEK, NEXT))
    connection.invalidate.assert_called_once()


@pytest.mark.parametrize("dialect,wanted", [("mysql", True), ("sqlite", False)])
def test_reporting_dialect(dialect, wanted):
    db = SimpleNamespace(get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name=dialect)))
    assert uses_mysql(db) is wanted


@pytest.mark.skipif(not MYSQL, reason="Requires migrated local MySQL")
def test_mysql_reporting_objects_and_indexes(system):
    bind = system[3]
    routines = dict(bind.execute(text(
        "SELECT ROUTINE_NAME, SECURITY_TYPE FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA=DATABASE() AND ROUTINE_TYPE='PROCEDURE'"
    )).all())
    assert all(routines[name] == "INVOKER" for name in (
        "sp_ts_report_summary", "sp_ts_approved_csv", "sp_ts_project_hours"
    ))
    view = bind.execute(text(
        "SELECT SECURITY_TYPE FROM information_schema.VIEWS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='vw_ts_approved_entries'"
    )).scalar_one()
    assert view == "INVOKER"
    indexes = set(bind.execute(text(
        "SELECT INDEX_NAME FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='timesheets'"
    )).scalars())
    assert {"ix_timesheets_week_status", "ix_timesheets_approver_week_status"} <= indexes


@pytest.mark.skipif(not MYSQL, reason="Requires migrated local MySQL")
def test_mysql_procedure_direct_invalid_actor_and_range(system):
    bind = system[3]
    ids = system[1]
    for params in [(None, WEEK, NEXT), (ids["employee"], "2096-01-03", NEXT)]:
        with bind.connection.cursor() as cursor:
            with pytest.raises(MySQLError) as exc:
                cursor.execute("CALL sp_ts_report_summary(%s,%s,%s)", params)
            assert exc.value.args[0] == 1644
    with Session(bind=bind, join_transaction_mode="create_savepoint") as db:
        actor = db.get(User, ids["employee"])
        actor.is_active = False
        db.flush()
        with bind.connection.cursor() as cursor:
            with pytest.raises(MySQLError) as exc:
                cursor.execute("CALL sp_ts_report_summary(%s,%s,%s)", (actor.id, WEEK, NEXT))
            assert exc.value.args[0] == 1644
        db.rollback()
    assert bind.execute(text("SELECT 1")).scalar_one() == 1


@pytest.mark.skipif(not MYSQL, reason="Requires migrated local MySQL")
def test_mysql_procedures_leave_connection_usable(system):
    approve(system)
    ids = system[1]
    with Session(bind=system[3], join_transaction_mode="create_savepoint") as db:
        args = (ids["employee"], date.fromisoformat(WEEK), date.fromisoformat(NEXT))
        assert len(call_report(db, "summary", args)) == 1
        assert len(call_report(db, "approved_csv", (*args, 10001))) == 1
        assert len(call_report(db, "projects", (*args, 2001))) == 1
        assert db.execute(text("SELECT 1")).scalar_one() == 1
