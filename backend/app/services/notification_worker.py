"""Leased, at-least-once email delivery. No network I/O inside DB transactions."""
from dataclasses import dataclass
from datetime import timedelta
import logging
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.notification_policy import NotificationPolicy, notification_policy
from app.core.security import utc_now
from app.db.session import SessionLocal
from app.models import Notification, NotificationEmailJob, User
from app.services.notification_mail import send_notification_email

logger = logging.getLogger(__name__)
JOB = NotificationEmailJob
ACTIVE = ("queued", "processing")


@dataclass(frozen=True)
class Claim:
    id: int
    token: str
    message_key: str
    mode: str


def claim_next(db: Session, rules: NotificationPolicy, *, now=None, only_job_id: int | None = None) -> tuple[str, Claim | None]:
    if rules.delivery == "disabled":
        return "disabled", None
    now = now or utc_now()
    # MySQL protects claims across workers and skips rows claimed in another transaction.
    # SQLite is used only for sequential disposable unit tests.
    query = select(JOB).where(JOB.delivery_mode == rules.delivery, JOB.status.in_(ACTIVE), JOB.available_at <= now)
    if only_job_id is not None:
        query = query.where(JOB.id == only_job_id)
    job = db.scalar(
        query.order_by(JOB.available_at, JOB.id).limit(1).with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if job is None:
        db.rollback()
        return "idle", None
    if job.attempts >= rules.max_attempts:
        job.status = "failed"
        job.claim_token = None
        job.last_error = "attempt_limit"
        db.commit()
        return "failed", None
    job.status = "processing"
    job.claim_token = uuid4().hex
    job.attempts += 1
    job.available_at = now + timedelta(seconds=rules.lease_seconds)
    result = Claim(job.id, job.claim_token, job.message_key, job.delivery_mode)
    db.commit()
    return "claimed", result


def current_recipient(db: Session, claim: Claim, *, now=None) -> tuple[str, bool] | None:
    row = db.execute(
        select(User.email, User.is_active).select_from(JOB)
        .join(Notification, JOB.notification_id == Notification.id)
        .join(User, Notification.recipient_id == User.id)
        .where(JOB.id == claim.id, JOB.claim_token == claim.token, JOB.status == "processing",
               JOB.delivery_mode == claim.mode, JOB.available_at > (now or utc_now()))
    ).one_or_none()
    return (row[0], row[1]) if row else None


def finish(db: Session, claim: Claim, outcome: str, rules: NotificationPolicy, *, now=None) -> str:
    if outcome not in ("sent", "delivery_error", "inactive_recipient"):
        raise ValueError("Invalid notification outcome")
    now = now or utc_now()
    job = db.scalar(select(JOB).where(
        JOB.id == claim.id, JOB.claim_token == claim.token, JOB.status == "processing",
        JOB.delivery_mode == claim.mode,
    ).with_for_update().execution_options(populate_existing=True))
    if job is None:
        db.rollback()
        return "stale"
    job.claim_token = None
    if outcome == "sent":
        job.status = "sent"
        job.sent_at = now
        job.last_error = None
    elif outcome == "inactive_recipient":
        job.status = "cancelled"
        job.last_error = "inactive_recipient"
    else:
        job.last_error = "delivery_error"
        if job.attempts >= rules.max_attempts:
            job.status = "failed"
        else:
            job.status = "queued"
            delay = min(3600, rules.base_retry_seconds * 2 ** (job.attempts - 1))
            job.available_at = now + timedelta(seconds=delay)
    status = job.status
    db.commit()
    return status


def process_one(session_factory=SessionLocal, rules=notification_policy, deliver=send_notification_email) -> str:
    with session_factory() as db:
        status, claim = claim_next(db, rules)
    if claim is None:
        return status
    # Resolve the current address just before sending rather than storing it
    # in a durable payload. No name or timesheet details are sent, even if the
    # account is changed during network I/O.
    with session_factory() as db:
        recipient = current_recipient(db, claim)
    if recipient is None:
        return "stale"
    address, active = recipient
    if not active:
        outcome = "inactive_recipient"
    else:
        try:
            deliver(address, claim.message_key, rules)
            outcome = "sent"
        except Exception:
            # Do not log SMTP response text, address, or credentials.
            logger.warning("Notification email delivery failed (job=%s)", claim.id)
            outcome = "delivery_error"
    with session_factory() as db:
        return finish(db, claim, outcome, rules)


def retry_failed(db: Session, job_id: int, rules: NotificationPolicy, *, now=None) -> bool:
    """Explicit operator retry of exactly one failed job in the configured mode."""
    if rules.delivery == "disabled":
        return False
    job = db.scalar(select(JOB).where(
        JOB.id == job_id, JOB.status == "failed", JOB.delivery_mode == rules.delivery,
    ).with_for_update().execution_options(populate_existing=True))
    if job is None:
        db.rollback()
        return False
    job.status = "queued"
    job.attempts = 0
    job.last_error = None
    job.available_at = now or utc_now()
    db.commit()
    return True
