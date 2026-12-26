"""Password recovery and self-service account management."""
from datetime import timedelta
import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import unauthorized
from app.core.recovery_policy import recovery
from app.core.security import hash_password, token_digest, utc_now, verify_password
from app.models import PasswordResetToken, User
from app.services.account_security import revoke_all_sessions
from app.services.common import audit, lock_user


def issue_reset(db: Session, email: str) -> tuple[str, str] | None:
    user_id = db.scalar(select(User.id).where(User.email == email))
    user = lock_user(db, user_id) if user_id is not None else None
    if not user or not user.is_active or user.email.casefold() != email:
        db.rollback()
        return None
    raw = secrets.token_urlsafe(32)
    db.add(PasswordResetToken(user_id=user.id, token_hash=token_digest(raw),
                              issued_version=user.auth_version,
                              expires_at=utc_now() + timedelta(minutes=recovery.expires_minutes)))
    address = user.email
    db.commit()
    return address, raw


def reset_password(db: Session, raw: str, password: str) -> str:
    digest = token_digest(raw)
    invalid = HTTPException(400, "Reset link is invalid or expired. Request a new link.")
    user_id = db.scalar(select(PasswordResetToken.user_id).where(PasswordResetToken.token_hash == digest))
    if user_id is None:
        raise invalid
    # All recovery, refresh, and account mutations serialize on the user row first.
    user = lock_user(db, user_id)
    record = db.scalar(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == digest,
    ).with_for_update().execution_options(populate_existing=True))
    if (not user or not user.is_active or not record or record.consumed_at is not None
            or record.expires_at <= utc_now() or record.issued_version != user.auth_version):
        raise invalid
    user.password_hash = hash_password(password)
    revoke_all_sessions(db, user)
    audit(db, user.id, "auth.password_reset", "user", user.id)
    address = user.email
    db.commit()
    return address


def _locked_account(db: Session, user_id: int, version: int) -> User:
    user = lock_user(db, user_id)
    if user is None or not user.is_active or user.auth_version != version:
        raise unauthorized()
    return user


def change_password(db: Session, user_id: int, version: int, current: str, new: str) -> str:
    user = _locked_account(db, user_id, version)
    if not verify_password(current, user.password_hash):
        # 400, not 401: an incorrect current password is not a failed access token.
        raise HTTPException(400, "Current password is incorrect.")
    if verify_password(new, user.password_hash):
        raise HTTPException(422, "Choose a different password.")
    user.password_hash = hash_password(new)
    revoke_all_sessions(db, user)
    audit(db, user.id, "auth.password_changed", "user", user.id)
    address = user.email
    db.commit()
    return address


def logout_all(db: Session, user_id: int, version: int) -> None:
    user = _locked_account(db, user_id, version)
    revoke_all_sessions(db, user)
    audit(db, user.id, "auth.sessions_revoked", "user", user.id)
    db.commit()


def update_profile(db: Session, user_id: int, version: int, full_name: str) -> User:
    user = _locked_account(db, user_id, version)
    user.full_name = full_name
    audit(db, user.id, "user.profile_updated", "user", user.id)
    db.commit()
    db.refresh(user)
    return user
