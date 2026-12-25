from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, Db, Employee
from app.models import TimesheetStatus
from app.schemas.common import Page
from app.schemas.timesheet import EntriesReplace, TimesheetCreate, TimesheetOut, TimesheetSummary
from app.services import timesheets as service

router = APIRouter(prefix="/timesheets", tags=["Timesheets"])


@router.get("", response_model=Page[TimesheetSummary])
def list_timesheets(
    db: Db, actor: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status: TimesheetStatus | None = None,
    week_start: date | None = None,
    employee_id: Annotated[int | None, Query(ge=1)] = None,
):
    items, total = service.list_sheets(db, actor, page=page, page_size=page_size,
                                       status=status, week_start=week_start, employee_id=employee_id)
    return Page[TimesheetSummary](items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=TimesheetOut, status_code=201)
def create_timesheet(payload: TimesheetCreate, db: Db, actor: Employee):
    return service.create_sheet(db, actor, payload.week_start)


@router.get("/{timesheet_id}", response_model=TimesheetOut)
def get_timesheet(timesheet_id: int, db: Db, actor: CurrentUser):
    return service.detail(service.get_sheet(db, actor, timesheet_id), actor)


@router.put("/{timesheet_id}/entries", response_model=TimesheetOut)
def replace_entries(timesheet_id: int, payload: EntriesReplace, db: Db, actor: Employee):
    return service.replace_entries(db, actor, timesheet_id, payload)


@router.post("/{timesheet_id}/submit", response_model=TimesheetOut)
def submit(timesheet_id: int, db: Db, actor: Employee):
    return service.submit_sheet(db, actor, timesheet_id)
