"""Role-scoped reports using the Phase 3 real JWT integration fixture.

RUN_API_DB_TESTS=1 runs these tests against the migrated developer MySQL
database, under the same rollback-only isolation used in Phase 3.
"""
import csv
import io
from decimal import Decimal

import pytest

from tests.test_phase3_api import (
    system, hashed_password, request, assert_status, create_sheet, data_entry, save, submit,
)
from app.services import reports

WEEK = "2096-01-02"
NEXT = "2096-01-09"
PARAMS = {"from_week": WEEK, "to_week": NEXT}


def get_summary(system, role, params=PARAMS):
    response = request(system, "GET", "/reports/summary", role, params=params)
    assert response.headers.get("cache-control") == "no-store"
    return assert_status(response, 200)


def csv_rows(response):
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def approve(system, employee="employee", manager="manager", week=WEEK, *, other=False, notes=None):
    ids = system[1]
    sheet = create_sheet(system, employee, week)
    entry = data_entry(
        system, project=ids["project2"] if other else ids["project"],
        task=ids["wrong_task"] if other else ids["task"], hours="7.50",
    )
    if notes is not None:
        entry["notes"] = notes
    assert_status(save(system, sheet, [entry], employee), 200)
    assert_status(submit(system, sheet, employee), 200)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", manager, json={}), 200)
    return sheet


@pytest.mark.parametrize("path", ["/reports/summary", "/reports/approved.csv"])
def test_requires_authentication(system, path):
    assert_status(request(system, "GET", path, params=PARAMS), 401)


@pytest.mark.parametrize("params", [
    {"from_week": "2096-01-03", "to_week": NEXT},
    {"from_week": NEXT, "to_week": WEEK},
    {"from_week": "2096-01-02", "to_week": "2097-02-04"},
    {"from_week": WEEK},
])
def test_invalid_range(system, params):
    for path in ("/reports/summary", "/reports/approved.csv"):
        assert_status(request(system, "GET", path, "employee", params=params), 422)


def test_empty_personal_report(system):
    data = get_summary(system, "employee")
    assert data["total_timesheets"] == 0
    assert data["statuses"] == dict(draft=0, submitted=0, approved=0, rejected=0)
    assert Decimal(data["total_hours"]) == 0
    assert csv_rows(request(system, "GET", "/reports/approved.csv", "employee", params=PARAMS)) == []


def test_totals_statuses_scopes_and_billing(system):
    before = get_summary(system, "admin")
    approve(system)
    approve(system, "other", "other_manager", other=True)
    draft = create_sheet(system, "employee", NEXT)
    assert_status(save(system, draft, [data_entry(system, hours="2.25")]), 200)
    own = get_summary(system, "employee")
    assert own["total_timesheets"] == 2
    assert own["statuses"]["draft"] == 1 and own["statuses"]["approved"] == 1
    assert Decimal(own["total_hours"]) == Decimal("9.75")
    assert Decimal(own["billable_hours"]) == Decimal("9.75")
    assert Decimal(own["approved_hours"]) == Decimal("7.50")
    manager = get_summary(system, "manager")
    assert manager["total_timesheets"] == 1
    assert Decimal(manager["total_hours"]) == Decimal("7.50")
    other_manager = get_summary(system, "other_manager")
    assert other_manager["total_timesheets"] == 1
    assert Decimal(other_manager["billable_hours"]) == 0
    assert Decimal(other_manager["non_billable_hours"]) == Decimal("7.50")
    after = get_summary(system, "admin")
    assert after["total_timesheets"] - before["total_timesheets"] == 3
    assert Decimal(after["total_hours"]) - Decimal(before["total_hours"]) == Decimal("17.25")
    assert Decimal(after["approved_hours"]) - Decimal(before["approved_hours"]) == Decimal("15")


def test_empty_draft_is_counted_and_end_week_is_inclusive(system):
    create_sheet(system, "employee", NEXT)
    data = get_summary(system, "employee")
    assert data["total_timesheets"] == 1
    assert Decimal(data["total_hours"]) == 0
    assert get_summary(system, "employee", {"from_week":WEEK,"to_week":WEEK})["total_timesheets"] == 0


def test_csv_approved_only_and_role_isolation(system):
    first = approve(system, notes=' =HYPERLINK("example","label"), test\nnext line')
    second = approve(system, "other", "other_manager", other=True)
    draft = create_sheet(system, "employee", NEXT)
    assert_status(save(system, draft, [data_entry(system, hours="2.25")]), 200)
    response = request(system, "GET", "/reports/approved.csv", "manager", params=PARAMS)
    rows = csv_rows(response)
    assert len(rows) == 1 and rows[0]["timesheet_id"] == str(first["id"])
    assert rows[0]["hours"] == "7.50" and rows[0]["billable"] == "yes"
    assert rows[0]["work_notes"].startswith("'")
    assert rows[0]["work_date"] == WEEK
    assert "hourly_rate" not in rows[0]
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment;" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    own = csv_rows(request(system, "GET", "/reports/approved.csv", "employee", params=PARAMS))
    assert own == rows
    other = csv_rows(request(system, "GET", "/reports/approved.csv", "other_manager", params=PARAMS))
    assert len(other) == 1 and other[0]["timesheet_id"] == str(second["id"])
    assert other[0]["billable"] == "no"
    admin_rows = csv_rows(request(system, "GET", "/reports/approved.csv", "admin", params=PARAMS))
    assert {str(first["id"]),str(second["id"])} <= {row["timesheet_id"] for row in admin_rows}
    assert str(draft["id"]) not in {row["timesheet_id"] for row in admin_rows}


def test_approved_billing_uses_original_entry_snapshot(system):
    approve(system)
    assert_status(request(system,"PATCH",f"/projects/{system[1]['project']}","admin",
                          json={"is_billable":False}),200)
    data = get_summary(system, "employee")
    assert Decimal(data["approved_billable_hours"]) == Decimal("7.50")
    assert csv_rows(request(system,"GET","/reports/approved.csv","employee",params=PARAMS))[0]["billable"] == "yes"


def test_export_limit_is_explicit(system, monkeypatch):
    approve(system)
    monkeypatch.setattr(reports,"MAX_EXPORT_ENTRIES",0)
    response = request(system, "GET", "/reports/approved.csv", "employee", params=PARAMS)
    assert response.status_code == 413


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@SUM(A1)", "  =1", "\tdata", "\ntext"])
def test_spreadsheet_formula_guard(value):
    assert reports.spreadsheet_text(value).startswith("'")


def test_normal_csv_text_preserved():
    assert reports.spreadsheet_text('Plain "quoted" text, line') == 'Plain "quoted" text, line'


def test_pending_and_rejected_entries_never_exported(system):
    pending = create_sheet(system, "employee", WEEK)
    assert_status(save(system, pending, [data_entry(system, hours="1.50")]), 200)
    assert_status(submit(system, pending), 200)
    rejected = create_sheet(system, "employee", NEXT)
    assert_status(save(system, rejected, [data_entry(system, hours="2.25")]), 200)
    assert_status(submit(system, rejected), 200)
    assert_status(request(system, "POST", f"/approvals/{rejected['id']}/reject", "manager",
                          json={"comment": "Correct work notes"}), 200)
    data = get_summary(system, "manager")
    assert data["statuses"]["submitted"] == 1 and data["statuses"]["rejected"] == 1
    assert Decimal(data["total_hours"]) == Decimal("3.75")
    assert Decimal(data["approved_hours"]) == 0
    assert csv_rows(request(system,"GET","/reports/approved.csv","manager",params=PARAMS)) == []


def test_multiple_entries_do_not_duplicate_sheet_counts(system):
    sheet = create_sheet(system, week=WEEK)
    assert_status(save(system, sheet, [data_entry(system, day=0, hours="7.50"),
                                     data_entry(system, day=1, hours="8.00")]), 200)
    data = get_summary(system, "employee")
    assert data["total_timesheets"] == 1
    assert data["statuses"]["draft"] == 1
    assert Decimal(data["total_hours"]) == Decimal("15.50")

