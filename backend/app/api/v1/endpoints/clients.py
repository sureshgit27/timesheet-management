from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.dependencies import Admin, Db
from app.models import Client
from app.schemas.common import Page
from app.schemas.project import ClientCreate, ClientOut, ClientUpdate
from app.services.common import page_query
from app.services import catalog as service

router = APIRouter(prefix="/clients", tags=["Clients"])


@router.get("", response_model=Page[ClientOut])
def list_clients(
    db: Db, actor: Admin,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    active: bool | None = None,
):
    stmt = select(Client).order_by(Client.id)
    if active is not None:
        stmt = stmt.where(Client.is_active == active)
    items, total = page_query(db, stmt, page, page_size)
    return Page[ClientOut](items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=ClientOut, status_code=201)
def create_client(payload: ClientCreate, db: Db, actor: Admin):
    return service.create_client(db, actor, payload)


@router.get("/{client_id}", response_model=ClientOut)
def get_client(client_id: int, db: Db, actor: Admin):
    return service.client_by_id(db, client_id)


@router.patch("/{client_id}", response_model=ClientOut)
def update_client(client_id: int, payload: ClientUpdate, db: Db, actor: Admin):
    return service.update_client(db, actor, client_id, payload)


@router.delete("/{client_id}", response_model=ClientOut)
def deactivate_client(client_id: int, db: Db, actor: Admin):
    return service.update_client(db, actor, client_id, ClientUpdate(is_active=False))
