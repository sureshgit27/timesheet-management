"""In-app notices plus a transactional, mode-isolated email queue."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, ID_TYPE, MYSQL_OPTIONS


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("recipient_id", "approval_event_id"),
        Index("ix_notifications_recipient_id_id", "recipient_id", "id"),
        Index("ix_notifications_recipient_read_id", "recipient_id", "read_at", "id"),
        MYSQL_OPTIONS,
    )
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    approval_event_id: Mapped[int] = mapped_column(ID_TYPE, ForeignKey("approval_events.id", ondelete="RESTRICT"), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime())
    created_at: Mapped[datetime] = mapped_column(DateTime(), server_default=func.current_timestamp(), nullable=False)


class NotificationEmailJob(Base):
    __tablename__ = "notification_email_jobs"
    __table_args__ = (
        CheckConstraint("delivery_mode IN ('local', 'smtp')", name="delivery_mode"),
        CheckConstraint("status IN ('queued', 'processing', 'sent', 'failed', 'cancelled')", name="status"),
        CheckConstraint("attempts >= 0", name="nonnegative_attempts"),
        CheckConstraint(
            "(status = 'processing' AND claim_token IS NOT NULL)"
            " OR (status <> 'processing' AND claim_token IS NULL)", name="claim_state",
        ),
        CheckConstraint(
            "(status = 'sent' AND sent_at IS NOT NULL)"
            " OR (status <> 'sent' AND sent_at IS NULL)", name="sent_state",
        ),
        Index("ix_notification_email_jobs_due", "delivery_mode", "status", "available_at", "id"),
        MYSQL_OPTIONS,
    )
    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    notification_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("notifications.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    message_key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    delivery_mode: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="queued", server_default="queued", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer(), default=0, server_default=text("0"), nullable=False)
    # Next scheduled attempt when queued; lease expiry when processing.
    available_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    claim_token: Mapped[str | None] = mapped_column(String(32))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime())
    last_error: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(), server_default=func.current_timestamp(), nullable=False)
