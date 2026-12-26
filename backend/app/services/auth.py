import secrets
from uuid import uuid4

from fastapi import HTTPException
from jwt.exceptions import InvalidTokenError as JWTError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.dependencies import unauthorized
from app.core.config import settings
from app.core.security import (
    create_token, decode_token, hash_password, token_digest, utc_now, verify_password,
)
from app.models import RefreshToken, User, UserRole
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services.common import audit, lock_user

# Burn the same password verification work for unknown email addresses.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def register(db: Session, payload: RegisterRequest) -> User:
    if db.scalar(select(User.id).where(User.email == payload.email)) is not None:
        raise HTTPException(409, "Email is already registered")
    user = User(
        full_name=payload.full_name, email=payload.email,
        password_hash=hash_password(payload.password.get_secret_value()),
        role=UserRole.EMPLOYEE, is_active=True,
    )
    db.add(user)
    db.flush()
    audit(db, user.id, "user.registered", "user", user.id)
    db.commit()
    db.refresh(user)
    return user


def _new_session(db: Session, user: User, family_id: str, csrf: str) -> tuple[TokenResponse, str]:
    access, _ = create_token(user.id, "access", auth_version=user.auth_version)
    refresh, expires_at = create_token(user.id, "refresh", family_id=family_id, csrf_token=csrf, auth_version=user.auth_version)
    db.add(RefreshToken(
        user_id=user.id, token_hash=token_digest(refresh), family_id=family_id,
        expires_at=expires_at,
    ))
    response = TokenResponse(
        access_token=access, expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        csrf_token=csrf, user=UserOut.model_validate(user),
    )
    return response, refresh


def login(db: Session, payload: LoginRequest) -> tuple[TokenResponse, str]:
    user = db.scalar(select(User).where(User.email == payload.email))
    verified_hash = user.password_hash if user else _DUMMY_HASH
    verified = verify_password(
        payload.password.get_secret_value(), verified_hash,
    )
    if not verified or user is None or not user.is_active:
        raise unauthorized("Invalid email or password")
    current = lock_user(db, user.id)
    if current is None or not current.is_active or current.password_hash != verified_hash or current.email != payload.email:
        raise unauthorized("Invalid email or password")
    response, raw = _new_session(db, current, str(uuid4()), secrets.token_urlsafe(32))
    db.commit()
    return response, raw


def read_refresh_claims(raw: str, csrf: str) -> dict:
    try:
        claims = decode_token(raw, "refresh")
    except JWTError:
        raise unauthorized("Invalid or expired refresh token") from None
    if not secrets.compare_digest(claims["csrf"].encode(), csrf.encode()):
        raise HTTPException(403, "Invalid CSRF token")
    return claims


def revoke_family(db: Session, user_id: int, family_id: str) -> None:
    db.execute(update(RefreshToken).where(
        RefreshToken.user_id == user_id,
        RefreshToken.family_id == family_id,
        RefreshToken.revoked_at.is_(None),
    ).values(revoked_at=utc_now()))


def refresh(db: Session, raw: str, csrf: str) -> tuple[TokenResponse, str]:
    claims = read_refresh_claims(raw, csrf)
    user = lock_user(db, int(claims["sub"]))
    if user is None or not user.is_active or user.auth_version != claims["ver"]:
        raise unauthorized()
    record = db.scalar(select(RefreshToken).where(
        RefreshToken.token_hash == token_digest(raw),
        RefreshToken.user_id == user.id,
        RefreshToken.family_id == claims["family_id"],
    ).with_for_update().execution_options(populate_existing=True))
    if record is None:
        raise unauthorized("Invalid refresh token")
    if record.revoked_at is not None:
        # A previously rotated token has been presented. Revoke the full family.
        revoke_family(db, user.id, record.family_id)
        audit(db, user.id, "auth.refresh_reuse", "user", user.id)
        db.commit()
        raise unauthorized("Refresh session expired; log in again")
    if record.expires_at <= utc_now():
        raise unauthorized("Refresh session expired")
    record.revoked_at = utc_now()
    result, new_raw = _new_session(db, user, record.family_id, csrf)
    db.commit()
    return result, new_raw


def logout(db: Session, raw: str, csrf: str) -> None:
    claims = read_refresh_claims(raw, csrf)
    user_id = int(claims["sub"])
    user = lock_user(db, user_id)
    if user and user.auth_version == claims["ver"]:
        revoke_family(db, user_id, claims["family_id"])
        db.commit()
