from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import Admin, AdminOrManager, CurrentUser, Db
from app.models import ProjectStatus
from app.schemas.common import Page
from app.schemas.project import (
    AssignmentCreate, AssignmentOut, ProjectCreate, ProjectOut, ProjectUpdate,
    TaskCreate, TaskOut, TaskUpdate,
)
from app.services import catalog as service

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    db: Db, actor: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status: ProjectStatus | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
):
    items, total = service.list_projects(db, actor, page=page, page_size=page_size,
                                         status=status, search=search)
    return Page[ProjectOut](items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Db, actor: Admin):
    return service.project_out(service.create_project(db, actor, payload), actor)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, db: Db, actor: CurrentUser):
    return service.project_out(service.project_by_id(db, actor, project_id), actor)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, payload: ProjectUpdate, db: Db, actor: AdminOrManager):
    return service.project_out(service.update_project(db, actor, project_id, payload), actor)


@router.delete("/{project_id}", response_model=ProjectOut)
def archive_project(project_id: int, db: Db, actor: AdminOrManager):
    return service.project_out(service.update_project(
        db, actor, project_id, ProjectUpdate(status=ProjectStatus.ARCHIVED)
    ), actor)


@router.get("/{project_id}/tasks", response_model=Page[TaskOut], tags=["Tasks"])
def list_tasks(
    project_id: int, db: Db, actor: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, total = service.list_tasks(db, actor, project_id, page=page, page_size=page_size)
    return Page[TaskOut](items=items, total=total, page=page, page_size=page_size)


@router.post("/{project_id}/tasks", response_model=TaskOut, status_code=201, tags=["Tasks"])
def create_task(project_id: int, payload: TaskCreate, db: Db, actor: AdminOrManager):
    return service.create_task(db, actor, project_id, payload)


@router.get("/{project_id}/tasks/{task_id}", response_model=TaskOut, tags=["Tasks"])
def get_task(project_id: int, task_id: int, db: Db, actor: CurrentUser):
    return service.task_by_id(db, actor, project_id, task_id)


@router.patch("/{project_id}/tasks/{task_id}", response_model=TaskOut, tags=["Tasks"])
def update_task(project_id: int, task_id: int, payload: TaskUpdate, db: Db, actor: AdminOrManager):
    return service.update_task(db, actor, project_id, task_id, payload)


@router.delete("/{project_id}/tasks/{task_id}", response_model=TaskOut, tags=["Tasks"])
def deactivate_task(project_id: int, task_id: int, db: Db, actor: AdminOrManager):
    return service.update_task(db, actor, project_id, task_id, TaskUpdate(is_active=False))


@router.get("/{project_id}/assignments", response_model=Page[AssignmentOut], tags=["Assignments"])
def list_assignments(
    project_id: int, db: Db, actor: AdminOrManager,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, total = service.list_assignments(db, actor, project_id, page=page, page_size=page_size)
    return Page[AssignmentOut](items=items, total=total, page=page, page_size=page_size)


@router.post("/{project_id}/assignments", response_model=AssignmentOut, tags=["Assignments"])
def assign_employee(project_id: int, payload: AssignmentCreate, db: Db, actor: AdminOrManager):
    return service.set_assignment(db, actor, project_id, payload.employee_id, True)


@router.delete("/{project_id}/assignments/{employee_id}", response_model=AssignmentOut, tags=["Assignments"])
def deactivate_assignment(project_id: int, employee_id: int, db: Db, actor: AdminOrManager):
    return service.set_assignment(db, actor, project_id, employee_id, False)
