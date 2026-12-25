from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import Admin, AdminOrManager, Db
from app.models import UserRole
from app.schemas.common import Page
from app.schemas.user import AdminUserCreate, UserOut, UserUpdate
from app.services import users as service

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("", response_model=Page[UserOut])
def list_users(
    db: Db, actor: AdminOrManager,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    role: UserRole | None = None, active: bool | None = None,
):
    items, total = service.list_users(
        db, actor, page=page, page_size=page_size, role=role, active=active,
    )
    return Page[UserOut](items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=UserOut, status_code=201)
def create_user(payload: AdminUserCreate, db: Db, actor: Admin):
    return service.create_user(db, actor, payload)


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Db, actor: AdminOrManager):
    return service.get_user(db, actor, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, db: Db, actor: Admin):
    return service.update_user(db, actor, user_id, payload)


@router.delete("/{user_id}", response_model=UserOut)
def deactivate_user(user_id: int, db: Db, actor: Admin):
    return service.update_user(db, actor, user_id, UserUpdate(is_active=False))
