"""Read-only, scoped report response contracts."""
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class StatusTotals(BaseModel):
    draft: int = 0
    submitted: int = 0
    approved: int = 0
    rejected: int = 0


class ReportSummary(BaseModel):
    from_week: date
    to_week: date
    total_timesheets: int
    statuses: StatusTotals
    total_hours: Decimal
    billable_hours: Decimal
    non_billable_hours: Decimal
    approved_hours: Decimal
    approved_billable_hours: Decimal


class ProjectHours(BaseModel):
    project_id: int
    project_code: str
    project_name: str
    total_hours: Decimal
    billable_hours: Decimal
    non_billable_hours: Decimal
    approved_hours: Decimal


class ProjectHoursReport(BaseModel):
    from_week: date
    to_week: date
    items: list[ProjectHours]
