"""Read-only reporting; preserves recorded billing snapshots and timesheet RBAC."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.reporting import call_report, uses_mysql
from app.models import Project, Task, Timesheet, TimesheetEntry, TimesheetStatus, User
from app.schemas.report import ProjectHours, ProjectHoursReport, ReportSummary, StatusTotals
from app.services.timesheets import scope

MAX_EXPORT_ENTRIES = 10_000
MAX_PROJECTS = 2_000
ZERO = Decimal("0.00")


def validate_weeks(from_week: date, to_week: date) -> None:
    """Inclusive Monday-to-Monday window of at most 53 weeks."""
    if from_week.year < 1000 or to_week > date.max - timedelta(days=6):
        raise HTTPException(422, "Report weeks are outside the supported date range")
    if from_week.weekday() != 0 or to_week.weekday() != 0:
        raise HTTPException(422, "Report boundaries must be Mondays")
    if to_week < from_week or (to_week - from_week).days > 364:
        raise HTTPException(422, "Select an ordered range of at most 53 weeks")


def _conditions(actor: User, from_week: date, to_week: date):
    return (
        scope(actor),
        Timesheet.week_start >= from_week,
        Timesheet.week_start <= to_week,
    )


def summary(db: Session, actor: User, from_week: date, to_week: date) -> ReportSummary:
    validate_weeks(from_week, to_week)
    # Outer join includes empty draft sheets; count distinct sheets, not entry rows.
    statement = (
        select(
            Timesheet.status,
            func.count(func.distinct(Timesheet.id)),
            func.coalesce(func.sum(TimesheetEntry.hours), 0),
            func.coalesce(func.sum(case(
                (TimesheetEntry.is_billable.is_(True), TimesheetEntry.hours),
                else_=0,
            )), 0),
        )
        .select_from(Timesheet)
        .outerjoin(TimesheetEntry, TimesheetEntry.timesheet_id == Timesheet.id)
        .where(*_conditions(actor, from_week, to_week))
        .group_by(Timesheet.status)
    )
    counts = {status.value: 0 for status in TimesheetStatus}
    hours = billable = approved = approved_billable = ZERO
    rows = (
        call_report(db, "summary", (actor.id, from_week, to_week))
        if uses_mysql(db) else db.execute(statement)
    )
    for status, number, total, bill in rows:
        status = TimesheetStatus(status)
        counts[status.value] = int(number)
        total, bill = Decimal(total), Decimal(bill)
        hours += total
        billable += bill
        if status == TimesheetStatus.APPROVED:
            approved = total
            approved_billable = bill
    return ReportSummary(
        from_week=from_week, to_week=to_week,
        total_timesheets=sum(counts.values()), statuses=StatusTotals(**counts),
        total_hours=hours, billable_hours=billable,
        non_billable_hours=hours - billable, approved_hours=approved,
        approved_billable_hours=approved_billable,
    )


def spreadsheet_text(value: str | None) -> str:
    """Neutralize formula-leading user-controlled text for spreadsheet readers."""
    text = (value or "").replace("\x00", "")
    stripped = text.lstrip().lstrip("\ufeff").lstrip()
    if text.startswith(("\t", "\r", "\n")) or stripped.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def approved_csv(db: Session, actor: User, from_week: date, to_week: date) -> bytes:
    validate_weeks(from_week, to_week)
    stmt = (
        select(
            Timesheet.id, Timesheet.week_start, Timesheet.employee_id, User.full_name,
            Project.code, Project.name, Task.name, TimesheetEntry.day_index,
            TimesheetEntry.hours, TimesheetEntry.is_billable, TimesheetEntry.notes,
        )
        .select_from(Timesheet)
        .join(TimesheetEntry, TimesheetEntry.timesheet_id == Timesheet.id)
        .join(User, User.id == Timesheet.employee_id)
        .join(Project, Project.id == TimesheetEntry.project_id)
        .join(Task, (Task.id == TimesheetEntry.task_id) & (Task.project_id == TimesheetEntry.project_id))
        .where(*_conditions(actor, from_week, to_week), Timesheet.status == TimesheetStatus.APPROVED)
        .order_by(Timesheet.week_start, Timesheet.id, TimesheetEntry.day_index, TimesheetEntry.id)
        .limit(MAX_EXPORT_ENTRIES + 1)
    )
    rows = (
        call_report(db, "approved_csv", (actor.id, from_week, to_week, MAX_EXPORT_ENTRIES + 1))
        if uses_mysql(db) else db.execute(stmt).all()
    )
    if len(rows) > MAX_EXPORT_ENTRIES:
        raise HTTPException(413, "Report exceeds 10,000 entries; choose a shorter week range")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow([
        "timesheet_id", "week_start", "employee_id", "employee", "project_code", "project",
        "task", "work_date", "hours", "billable", "work_notes",
    ])
    for sheet_id, week, employee_id, name, code, project, task, day, hours, billable, notes in rows:
        writer.writerow([
            sheet_id, week.isoformat(), employee_id, spreadsheet_text(name),
            spreadsheet_text(code), spreadsheet_text(project), spreadsheet_text(task),
            (week + timedelta(days=day)).isoformat(), format(hours, ".2f"),
            "yes" if billable else "no", spreadsheet_text(notes),
        ])
    # UTF-8 BOM is understood by Excel; rates and confidential auth data are never exported.
    return buffer.getvalue().encode("utf-8-sig")



def project_hours(db: Session, actor: User, from_week: date, to_week: date) -> ProjectHoursReport:
    """One row per visible project containing recorded hours in the date range."""
    validate_weeks(from_week, to_week)
    stmt = (
        select(
            Project.id, Project.code, Project.name,
            func.sum(TimesheetEntry.hours),
            func.sum(case((TimesheetEntry.is_billable.is_(True), TimesheetEntry.hours), else_=0)),
            func.sum(case((Timesheet.status == TimesheetStatus.APPROVED, TimesheetEntry.hours), else_=0)),
        )
        .select_from(Timesheet)
        .join(TimesheetEntry, TimesheetEntry.timesheet_id == Timesheet.id)
        .join(Project, Project.id == TimesheetEntry.project_id)
        .where(*_conditions(actor, from_week, to_week))
        .group_by(Project.id, Project.code, Project.name)
        .order_by(Project.code, Project.id)
        .limit(MAX_PROJECTS + 1)
    )
    rows = (
        call_report(db, "projects", (actor.id, from_week, to_week, MAX_PROJECTS + 1))
        if uses_mysql(db) else db.execute(stmt).all()
    )
    if len(rows) > MAX_PROJECTS:
        raise HTTPException(413, "Report exceeds 2,000 projects; choose a shorter week range")
    items = [
        ProjectHours(
            project_id=project_id, project_code=code, project_name=name,
            total_hours=Decimal(total), billable_hours=Decimal(billable),
            non_billable_hours=Decimal(total) - Decimal(billable),
            approved_hours=Decimal(approved),
        )
        for project_id, code, name, total, billable, approved in rows
    ]
    return ProjectHoursReport(from_week=from_week, to_week=to_week, items=items)
