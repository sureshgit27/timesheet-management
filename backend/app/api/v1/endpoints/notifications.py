from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.dependencies import CurrentUser, Db
from app.schemas.common import Page
from app.schemas.notification import MarkAllReadResult, NotificationOut, UnreadCount
from app.services import notifications as service

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=Page[NotificationOut])
def list_notifications(
    db: Db, user: CurrentUser,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: bool = False,
):
    items, total = service.list_notifications(db, user.id, page=page, page_size=page_size, unread_only=unread_only)
    return Page[NotificationOut](items=items, total=total, page=page, page_size=page_size)


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(db: Db, user: CurrentUser):
    return UnreadCount(count=service.unread_count(db, user.id))


@router.post("/read-all", response_model=MarkAllReadResult)
def mark_all_read(db: Db, user: CurrentUser):
    return MarkAllReadResult(updated=service.mark_all_read(db, user.id))


@router.post("/{notification_id}/read", status_code=204)
def mark_read(notification_id: int, db: Db, user: CurrentUser):
    service.mark_read(db, user.id, notification_id)
    return Response(status_code=204)
