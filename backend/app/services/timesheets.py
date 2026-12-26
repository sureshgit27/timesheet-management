"""Transactional weekly timesheet and approval operations."""
from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.security import utc_now
from app.models import (
    ApprovalAction, ApprovalEvent, Project, ProjectAssignment, ProjectStatus,
    Task, Timesheet, TimesheetEntry, TimesheetStatus, User, UserRole,
)
from app.schemas.timesheet import (
    ApprovalEventOut, EntriesReplace, EntryOut, TimesheetOut, TimesheetSummary,
)
from app.services.common import audit, page_query, require_active_role
from app.services.notifications import record_workflow_notification

EDITABLE = (TimesheetStatus.DRAFT, TimesheetStatus.REJECTED)


def scope(actor: User):
    if actor.role == UserRole.EMPLOYEE:
        return Timesheet.employee_id == actor.id
    if actor.role == UserRole.MANAGER:
        return Timesheet.approver_id == actor.id
    return True


def _related(detail: bool):
    options = [
        joinedload(Timesheet.employee),
        joinedload(Timesheet.approver),
        selectinload(Timesheet.entries),
    ]
    if detail:
        options.extend([
            selectinload(Timesheet.entries).joinedload(TimesheetEntry.task),
            selectinload(Timesheet.entries).joinedload(
                TimesheetEntry.assignment
            ).joinedload(ProjectAssignment.project),
            selectinload(Timesheet.approval_events).joinedload(ApprovalEvent.actor),
        ])
    return options


def get_sheet(db: Session, actor: User, sheet_id: int, *, lock: bool = False) -> Timesheet:
    stmt = select(Timesheet).where(Timesheet.id == sheet_id, scope(actor))
    if lock:
        stmt = stmt.with_for_update()
    else:
        stmt = stmt.options(*_related(detail=True))
    sheet = db.scalar(stmt.execution_options(populate_existing=True))
    if sheet is None:
        raise HTTPException(404, "Timesheet not found")
    return sheet


def totals(entries) -> tuple[list[Decimal], Decimal, Decimal]:
    days = [Decimal("0.00") for _ in range(7)]
    billable = Decimal("0.00")
    for entry in entries:
        days[entry.day_index] += entry.hours
        if entry.is_billable:
            billable += entry.hours
    return days, sum(days, Decimal("0.00")), billable


def summary(sheet: Timesheet) -> TimesheetSummary:
    days, total, billable = totals(sheet.entries)
    return TimesheetSummary(
        id=sheet.id, employee_id=sheet.employee_id, employee_name=sheet.employee.full_name,
        approver_id=sheet.approver_id,
        approver_name=sheet.approver.full_name if sheet.approver else None,
        week_start=sheet.week_start, week_end=sheet.week_start + timedelta(days=6),
        status=sheet.status, submitted_at=sheet.submitted_at, reviewed_at=sheet.reviewed_at,
        created_at=sheet.created_at, updated_at=sheet.updated_at,
        total_hours=total, billable_hours=billable, non_billable_hours=total - billable,
        daily_totals=days, weekly_warning=total > 40,
    )


def detail(sheet: Timesheet, actor: User) -> TimesheetOut:
    entries = [
        EntryOut(
            id=entry.id, project_id=entry.project_id,
            project_name=entry.assignment.project.name,
            task_id=entry.task_id, task_name=entry.task.name, day_index=entry.day_index,
            work_date=sheet.week_start + timedelta(days=entry.day_index),
            hours=entry.hours, notes=entry.notes, is_billable=entry.is_billable,
            hourly_rate=None if actor.role == UserRole.EMPLOYEE else entry.hourly_rate,
        )
        for entry in sorted(sheet.entries, key=lambda e: (e.project_id, e.task_id, e.day_index))
    ]
    events = [
        ApprovalEventOut(
            id=event.id, actor_id=event.actor_id, actor_name=event.actor.full_name,
            action=event.action, comment=event.comment, created_at=event.created_at,
        )
        for event in sheet.approval_events
    ]
    return TimesheetOut(**summary(sheet).model_dump(), entries=entries, approval_events=events)


def list_sheets(
    db: Session, actor: User, *, page: int, page_size: int,
    status: TimesheetStatus | None = None, week_start: date | None = None,
    employee_id: int | None = None,
):
    stmt = select(Timesheet).where(scope(actor)).options(
        *_related(detail=False)
    ).order_by(Timesheet.week_start.desc(), Timesheet.id.desc())
    if status is not None:
        stmt = stmt.where(Timesheet.status == status)
    if week_start is not None:
        stmt = stmt.where(Timesheet.week_start == week_start)
    if employee_id is not None:
        stmt = stmt.where(Timesheet.employee_id == employee_id)
    sheets, total = page_query(db, stmt, page, page_size)
    return [summary(sheet) for sheet in sheets], total


def create_sheet(db: Session, actor: User, week_start: date) -> TimesheetOut:
    require_active_role(db, actor.id, UserRole.EMPLOYEE)
    existing = db.scalar(select(Timesheet.id).where(
        Timesheet.employee_id == actor.id, Timesheet.week_start == week_start
    ).with_for_update())
    if existing is not None:
        raise HTTPException(409, "A timesheet already exists for this week")
    sheet = Timesheet(employee_id=actor.id, week_start=week_start)
    db.add(sheet)
    db.flush()
    sheet_id = sheet.id
    audit(db, actor.id, "timesheet.created", "timesheet", sheet_id)
    db.commit()
    return detail(get_sheet(db, actor, sheet_id), actor)


def _editable(sheet: Timesheet) -> None:
    if sheet.status not in EDITABLE:
        raise HTTPException(409, "Submitted and approved timesheets cannot be edited")


def _validate_and_lock_projects(db: Session, sheet: Timesheet, entries) -> dict[int, Project]:
    """Lock referenced catalog rows after the sheet lock; verify latest active state."""
    if not entries:
        return {}
    if len(entries) > 500:
        raise HTTPException(422, "Too many weekly entries")
    project_ids = {entry.project_id for entry in entries}
    task_ids = {entry.task_id for entry in entries}

    projects = {p.id: p for p in db.scalars(
        select(Project).where(Project.id.in_(project_ids)).order_by(Project.id)
        .with_for_update().execution_options(populate_existing=True)
    )}
    tasks = {task.id: task for task in db.scalars(
        select(Task).where(Task.id.in_(task_ids)).order_by(Task.id)
        .with_for_update().execution_options(populate_existing=True)
    )}
    assignments = {a.project_id: a for a in db.scalars(
        select(ProjectAssignment).where(
            ProjectAssignment.employee_id == sheet.employee_id,
            ProjectAssignment.project_id.in_(project_ids),
        ).order_by(ProjectAssignment.project_id).with_for_update()
        .execution_options(populate_existing=True)
    )}
    seen = set()
    daily = [Decimal("0.00")] * 7
    for entry in entries:
        project = projects.get(entry.project_id)
        task = tasks.get(entry.task_id)
        assignment = assignments.get(entry.project_id)
        if (
            project is None or project.status != ProjectStatus.ACTIVE
            or assignment is None or not assignment.is_active
            or task is None or not task.is_active or task.project_id != entry.project_id
        ):
            raise HTTPException(422, "Entry requires an active assigned project and matching active task")
        if not 0 <= entry.day_index <= 6 or not Decimal(0) < entry.hours <= Decimal(24):
            raise HTTPException(422, "Invalid entry day or hours")
        work_date = sheet.week_start + timedelta(days=entry.day_index)
        if (project.start_date and work_date < project.start_date) or (
            project.end_date and work_date > project.end_date
        ):
            raise HTTPException(422, "Entry date is outside project dates")
        key = (entry.project_id, entry.task_id, entry.day_index)
        if key in seen:
            raise HTTPException(422, "Duplicate project/task/day entry")
        seen.add(key)
        daily[entry.day_index] += entry.hours
        if daily[entry.day_index] > 24:
            raise HTTPException(422, "Daily hours exceed 24")
    return projects


def replace_entries(db: Session, actor: User, sheet_id: int, payload: EntriesReplace) -> TimesheetOut:
    require_active_role(db, actor.id, UserRole.EMPLOYEE)
    sheet = get_sheet(db, actor, sheet_id, lock=True)
    _editable(sheet)
    projects = _validate_and_lock_projects(db, sheet, payload.entries)
    db.execute(delete(TimesheetEntry).where(TimesheetEntry.timesheet_id == sheet.id))
    for entry in payload.entries:
        project = projects[entry.project_id]
        db.add(TimesheetEntry(
            timesheet_id=sheet.id, employee_id=actor.id,
            project_id=entry.project_id, task_id=entry.task_id, day_index=entry.day_index,
            hours=entry.hours, notes=entry.notes or None,
            is_billable=project.is_billable,
            hourly_rate=project.hourly_rate if project.is_billable else Decimal("0.00"),
        ))
    sheet.updated_at = utc_now()
    audit(db, actor.id, "timesheet.entries_replaced", "timesheet", sheet.id)
    db.commit()
    return detail(get_sheet(db, actor, sheet_id), actor)


def submit_sheet(db: Session, actor: User, sheet_id: int) -> TimesheetOut:
    employee = require_active_role(db, actor.id, UserRole.EMPLOYEE)
    sheet = get_sheet(db, actor, sheet_id, lock=True)
    _editable(sheet)
    entries = db.scalars(select(TimesheetEntry).where(
        TimesheetEntry.timesheet_id == sheet.id
    ).order_by(TimesheetEntry.id).with_for_update().execution_options(populate_existing=True)).all()
    if not entries:
        raise HTTPException(422, "Cannot submit an empty timesheet")
    if employee.manager_id is None or employee.manager_id == employee.id:
        raise HTTPException(409, "An active reporting manager must be assigned before submission")
    try:
        manager = require_active_role(db, employee.manager_id, UserRole.MANAGER)
    except HTTPException:
        raise HTTPException(409, "An active reporting manager must be assigned before submission") from None
    projects = _validate_and_lock_projects(db, sheet, entries)
    for entry in entries:
        project = projects[entry.project_id]
        entry.is_billable = project.is_billable
        entry.hourly_rate = project.hourly_rate if project.is_billable else Decimal("0.00")
    sheet.status = TimesheetStatus.SUBMITTED
    sheet.approver_id = manager.id
    sheet.submitted_at = utc_now()
    sheet.reviewed_at = None
    event = ApprovalEvent(timesheet_id=sheet.id, actor_id=actor.id, action=ApprovalAction.SUBMITTED)
    db.add(event)
    record_workflow_notification(db, event, manager.id)
    audit(db, actor.id, "timesheet.submitted", "timesheet", sheet.id)
    db.commit()
    return detail(get_sheet(db, actor, sheet_id), actor)


def decide_sheet(
    db: Session, actor: User, sheet_id: int, action: ApprovalAction, comment: str | None,
) -> TimesheetOut:
    require_active_role(db, actor.id, UserRole.MANAGER)
    sheet = get_sheet(db, actor, sheet_id, lock=True)
    if sheet.employee_id == actor.id:
        raise HTTPException(403, "Self-approval is not allowed")
    if sheet.status != TimesheetStatus.SUBMITTED:
        raise HTTPException(409, "Only submitted timesheets can be reviewed")
    if action not in (ApprovalAction.APPROVED, ApprovalAction.REJECTED):
        raise HTTPException(422, "Invalid decision")
    if action == ApprovalAction.REJECTED and not (comment and comment.strip()):
        raise HTTPException(422, "A rejection comment is required")
    sheet.status = TimesheetStatus(action.value)
    sheet.reviewed_at = utc_now()
    if sheet.submitted_at is None or sheet.reviewed_at < sheet.submitted_at:
        raise HTTPException(409, "Invalid submission timestamp")
    event = ApprovalEvent(timesheet_id=sheet.id, actor_id=actor.id, action=action, comment=comment)
    db.add(event)
    record_workflow_notification(db, event, sheet.employee_id)
    audit(db, actor.id, f"timesheet.{action.value}", "timesheet", sheet.id)
    db.commit()
    return detail(get_sheet(db, actor, sheet_id), actor)
