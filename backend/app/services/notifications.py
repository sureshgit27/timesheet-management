"""Notifications are written inside workflow transactions; no email I/O here."""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.notification_policy import notification_policy
from app.core.security import utc_now
from app.models import ApprovalEvent, Notification, NotificationEmailJob, Timesheet
from app.schemas.notification import NotificationOut


def record_workflow_notification(db: Session, event: ApprovalEvent, recipient_id: int) -> None:
    # Flush the event and workflow state first. The caller still owns commit.
    db.flush()
    notice = Notification(recipient_id=recipient_id, approval_event_id=event.id)
    db.add(notice)
    db.flush()
    mode = notification_policy.delivery
    if mode != "disabled":
        db.add(NotificationEmailJob(
            notification_id=notice.id, message_key=uuid4().hex, delivery_mode=mode,
            available_at=utc_now(),
        ))


def list_notifications(db: Session, recipient_id: int, *, page: int, page_size: int, unread_only: bool):
    filters = [Notification.recipient_id == recipient_id]
    if unread_only:
        filters.append(Notification.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(Notification).where(*filters)) or 0
    rows = db.execute(
        select(Notification, ApprovalEvent.action, ApprovalEvent.timesheet_id, Timesheet.week_start)
        .join(ApprovalEvent, Notification.approval_event_id == ApprovalEvent.id)
        .join(Timesheet, ApprovalEvent.timesheet_id == Timesheet.id)
        .where(*filters).order_by(Notification.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return [
        NotificationOut(id=notice.id, timesheet_id=sheet_id, action=action, week_start=week,
                        read_at=notice.read_at, created_at=notice.created_at)
        for notice, action, sheet_id, week in rows
    ], total


def unread_count(db: Session, recipient_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Notification).where(
        Notification.recipient_id == recipient_id, Notification.read_at.is_(None)
    )) or 0


def mark_read(db: Session, recipient_id: int, notice_id: int) -> None:
    owner_filter = (Notification.recipient_id == recipient_id, Notification.id == notice_id)
    result = db.execute(update(Notification).where(*owner_filter, Notification.read_at.is_(None)).values(read_at=utc_now()))
    if not result.rowcount:
        # Current read distinguishes a missing/unowned row from an already-read row.
        existing = db.scalar(select(Notification.id).where(*owner_filter).with_for_update())
        if existing is None:
            raise HTTPException(404, "Notification not found")
    db.commit()


def mark_all_read(db: Session, recipient_id: int) -> int:
    result = db.execute(update(Notification).where(
        Notification.recipient_id == recipient_id, Notification.read_at.is_(None)
    ).values(read_at=utc_now()))
    updated = result.rowcount
    db.commit()
    return updated
