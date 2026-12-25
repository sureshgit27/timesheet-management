from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from pydantic import Field, PositiveInt, StringConstraints, field_validator, model_validator

from app.models import ApprovalAction, TimesheetStatus
from app.schemas.common import InputModel, OutputModel

Hours = Annotated[Decimal, Field(gt=0, le=24, max_digits=4, decimal_places=2)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
WorkNotes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class TimesheetCreate(InputModel):
    week_start: date

    @field_validator("week_start")
    @classmethod
    def monday(cls, value: date) -> date:
        if value.weekday() != 0:
            raise ValueError("week_start must be a Monday")
        if value > date.max - timedelta(days=6):
            raise ValueError("Week is out of range")
        return value


class EntryInput(InputModel):
    project_id: PositiveInt
    task_id: PositiveInt
    day_index: int = Field(ge=0, le=6, strict=True)
    hours: Hours
    notes: WorkNotes | None = None


class EntriesReplace(InputModel):
    entries: list[EntryInput] = Field(max_length=500)

    @model_validator(mode="after")
    def validate_grid(self):
        seen = set()
        days = [Decimal(0)] * 7
        for entry in self.entries:
            key = (entry.project_id, entry.task_id, entry.day_index)
            if key in seen:
                raise ValueError("Duplicate project/task/day entry")
            seen.add(key)
            days[entry.day_index] += entry.hours
        for day, total in enumerate(days):
            if total > 24:
                raise ValueError(f"Day {day} exceeds 24 hours")
        return self


class ApprovalRequest(InputModel):
    comment: Comment | None = None


class RejectionRequest(InputModel):
    comment: Comment


class EntryOut(OutputModel):
    id: int
    project_id: int
    project_name: str
    task_id: int
    task_name: str
    day_index: int
    work_date: date
    hours: Decimal
    notes: str | None
    is_billable: bool
    hourly_rate: Decimal | None


class ApprovalEventOut(OutputModel):
    id: int
    actor_id: int
    actor_name: str
    action: ApprovalAction
    comment: str | None
    created_at: datetime


class TimesheetSummary(OutputModel):
    id: int
    employee_id: int
    employee_name: str
    approver_id: int | None
    approver_name: str | None
    week_start: date
    week_end: date
    status: TimesheetStatus
    submitted_at: datetime | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    total_hours: Decimal
    billable_hours: Decimal
    non_billable_hours: Decimal
    daily_totals: list[Decimal]
    weekly_warning: bool


class TimesheetOut(TimesheetSummary):
    entries: list[EntryOut]
    approval_events: list[ApprovalEventOut]
