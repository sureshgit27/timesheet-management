from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import Db, Manager
from app.models import ApprovalAction, TimesheetStatus
from app.schemas.common import Page
from app.schemas.timesheet import ApprovalRequest, RejectionRequest, TimesheetOut, TimesheetSummary
from app.services import timesheets as service

router = APIRouter(prefix="/approvals", tags=["Approvals"])


@router.get("/pending", response_model=Page[TimesheetSummary])
def pending(
    db: Db, actor: Manager,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, total = service.list_sheets(db, actor, page=page, page_size=page_size,
                                       status=TimesheetStatus.SUBMITTED)
    return Page[TimesheetSummary](items=items, total=total, page=page, page_size=page_size)


@router.post("/{timesheet_id}/approve", response_model=TimesheetOut)
def approve(timesheet_id: int, db: Db, actor: Manager, payload: ApprovalRequest | None = None):
    return service.decide_sheet(
        db, actor, timesheet_id, ApprovalAction.APPROVED, payload.comment if payload else None
    )


@router.post("/{timesheet_id}/reject", response_model=TimesheetOut)
def reject(timesheet_id: int, payload: RejectionRequest, db: Db, actor: Manager):
    return service.decide_sheet(db, actor, timesheet_id, ApprovalAction.REJECTED, payload.comment)
