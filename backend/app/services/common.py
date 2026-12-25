from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, User, UserRole


def audit(db: Session, actor_id: int | None, action: str, entity_type: str, entity_id: int | None = None):
    db.add(AuditLog(actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id))


def lock_user(db: Session, user_id: int) -> User | None:
    return db.scalar(
        select(User).where(User.id == user_id)
        .with_for_update().execution_options(populate_existing=True)
    )


def require_active_role(db: Session, user_id: int, role: UserRole) -> User:
    user = lock_user(db, user_id)
    if user is None or not user.is_active or user.role != role:
        raise HTTPException(422, f"An active {role.value} is required")
    return user


def page_query(db: Session, statement, page: int, page_size: int):
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    items = db.scalars(statement.offset((page - 1) * page_size).limit(page_size)).unique().all()
    return items, total
