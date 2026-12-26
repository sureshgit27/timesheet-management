from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import Project, ProjectStatus, Timesheet, TimesheetStatus, User, UserRole
from app.schemas.user import AdminUserCreate, UserUpdate
from app.services.account_security import revoke_all_sessions
from app.services.common import audit, lock_user, page_query, require_active_role


def list_users(db: Session, actor: User, *, page: int, page_size: int,
               role: UserRole | None = None, active: bool | None = None):
    stmt = select(User).order_by(User.id)
    if actor.role == UserRole.MANAGER:
        stmt = stmt.where(User.manager_id == actor.id, User.role == UserRole.EMPLOYEE)
    if role is not None:
        stmt = stmt.where(User.role == role)
    if active is not None:
        stmt = stmt.where(User.is_active == active)
    return page_query(db, stmt, page, page_size)


def get_user(db: Session, actor: User, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None or (
        actor.role == UserRole.MANAGER
        and (user.manager_id != actor.id or user.role != UserRole.EMPLOYEE)
    ):
        raise HTTPException(404, "User not found")
    return user


def create_user(db: Session, actor: User, payload: AdminUserCreate) -> User:
    if payload.manager_id:
        require_active_role(db, payload.manager_id, UserRole.MANAGER)
    if db.scalar(select(User.id).where(User.email == payload.email)) is not None:
        raise HTTPException(409, "Email is already registered")
    user = User(
        full_name=payload.full_name, email=payload.email,
        password_hash=hash_password(payload.password.get_secret_value()),
        role=payload.role, manager_id=payload.manager_id, is_active=True,
    )
    db.add(user)
    db.flush()
    audit(db, actor.id, "user.created", "user", user.id)
    db.commit()
    db.refresh(user)
    return user


def _ensure_manager_can_deactivate(db: Session, user: User) -> None:
    direct_reports = db.scalar(select(User.id).where(
        User.manager_id == user.id, User.is_active.is_(True),
    ).limit(1).with_for_update())
    owned_project = db.scalar(select(Project.id).where(
        Project.manager_id == user.id,
        Project.status.in_([ProjectStatus.ACTIVE, ProjectStatus.ON_HOLD]),
    ).limit(1).with_for_update())
    pending = db.scalar(select(Timesheet.id).where(
        Timesheet.approver_id == user.id, Timesheet.status == TimesheetStatus.SUBMITTED,
    ).limit(1).with_for_update())
    if direct_reports or owned_project or pending:
        raise HTTPException(409, "Reassign active reports and projects and resolve pending approvals first")


def update_user(db: Session, actor: User, user_id: int, payload: UserUpdate) -> User:
    target = lock_user(db, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    data = payload.model_dump(exclude_unset=True)
    if "manager_id" in data:
        if target.role != UserRole.EMPLOYEE:
            raise HTTPException(422, "Only employees have a reporting manager")
        if data["manager_id"] == target.id:
            raise HTTPException(422, "Self-management is not allowed")
        if data["manager_id"] is not None:
            require_active_role(db, data["manager_id"], UserRole.MANAGER)

    if data.get("is_active") is False:
        if target.role == UserRole.ADMIN:
            raise HTTPException(409, "Administrator deactivation requires an administrative recovery procedure")
        if target.role == UserRole.MANAGER:
            _ensure_manager_can_deactivate(db, target)
    if (target.is_active and data.get("is_active") is False) or (
        "email" in data and data["email"] != target.email
    ):
        revoke_all_sessions(db, target)

    for name, value in data.items():
        setattr(target, name, value)
    audit(db, actor.id, "user.updated", "user", target.id)
    db.commit()
    db.refresh(target)
    return target
