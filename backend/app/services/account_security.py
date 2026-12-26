"""Account-wide revocation; callers must hold the user row lock."""
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.security import utc_now
from app.models import PasswordResetToken, RefreshToken, User


def revoke_all_sessions(db: Session, user: User) -> None:
    now = utc_now()
    user.auth_version += 1
    db.execute(update(RefreshToken).where(
        RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None),
    ).values(revoked_at=now))
    db.execute(update(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.consumed_at.is_(None),
    ).values(consumed_at=now))
