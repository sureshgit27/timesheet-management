from datetime import date, datetime

from app.models.enums import ApprovalAction
from app.schemas.common import OutputModel


class NotificationOut(OutputModel):
    id: int
    timesheet_id: int
    action: ApprovalAction
    week_start: date
    read_at: datetime | None
    created_at: datetime


class UnreadCount(OutputModel):
    count: int


class MarkAllReadResult(OutputModel):
    updated: int
