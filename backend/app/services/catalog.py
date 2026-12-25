"""Scoped client/project/task and assignment services."""
from fastapi import HTTPException
from sqlalchemy import exists, select
from sqlalchemy.orm import Session, joinedload

from app.models import Client, Project, ProjectAssignment, ProjectStatus, Task, User, UserRole
from app.schemas.project import (
    AssignmentOut, ClientCreate, ClientUpdate, ProjectCreate, ProjectOut, ProjectUpdate,
    TaskCreate, TaskUpdate,
)
from app.services.common import audit, page_query, require_active_role


def client_by_id(db: Session, client_id: int, *, lock: bool = False) -> Client:
    stmt = select(Client).where(Client.id == client_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    client = db.scalar(stmt)
    if client is None:
        raise HTTPException(404, "Client not found")
    return client


def active_client(db: Session, client_id: int) -> Client:
    client = client_by_id(db, client_id, lock=True)
    if not client.is_active:
        raise HTTPException(422, "Client is inactive")
    return client


def create_client(db: Session, actor: User, payload: ClientCreate) -> Client:
    client = Client(**payload.model_dump())
    db.add(client)
    db.flush()
    audit(db, actor.id, "client.created", "client", client.id)
    db.commit()
    db.refresh(client)
    return client


def update_client(db: Session, actor: User, client_id: int, payload: ClientUpdate) -> Client:
    client = client_by_id(db, client_id, lock=True)
    data = payload.model_dump(exclude_unset=True)
    if data.get("is_active") is False:
        used = db.scalar(select(Project.id).where(
            Project.client_id == client.id,
            Project.status.in_([ProjectStatus.ACTIVE, ProjectStatus.ON_HOLD]),
        ).limit(1).with_for_update())
        if used:
            raise HTTPException(409, "Client has active or on-hold projects")
    for name, value in data.items():
        setattr(client, name, value)
    audit(db, actor.id, "client.updated", "client", client.id)
    db.commit()
    db.refresh(client)
    return client


def project_scope(actor: User):
    if actor.role == UserRole.MANAGER:
        return Project.manager_id == actor.id
    if actor.role == UserRole.EMPLOYEE:
        return (
            exists().where(
                ProjectAssignment.project_id == Project.id,
                ProjectAssignment.employee_id == actor.id,
                ProjectAssignment.is_active.is_(True),
            ) & (Project.status == ProjectStatus.ACTIVE)
        )
    return True


def project_by_id(db: Session, actor: User, project_id: int, *, lock: bool = False) -> Project:
    stmt = select(Project).where(Project.id == project_id, project_scope(actor))
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    project = db.scalar(stmt)
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


def project_out(project: Project, actor: User) -> ProjectOut:
    output = ProjectOut.model_validate(project)
    output.client_name = project.client.name if project.client else None
    output.manager_name = project.manager.full_name
    if actor.role == UserRole.EMPLOYEE:
        output.hourly_rate = None
    return output


def list_projects(db: Session, actor: User, *, page: int, page_size: int,
                  status: ProjectStatus | None, search: str | None):
    stmt = select(Project).where(project_scope(actor)).options(
        joinedload(Project.client), joinedload(Project.manager),
    ).order_by(Project.id)
    if status is not None:
        stmt = stmt.where(Project.status == status)
    if search:
        stmt = stmt.where(Project.name.contains(search, autoescape=True) |
                          Project.code.contains(search, autoescape=True))
    projects, total = page_query(db, stmt, page, page_size)
    return [project_out(project, actor) for project in projects], total


def create_project(db: Session, actor: User, payload: ProjectCreate) -> Project:
    require_active_role(db, payload.manager_id, UserRole.MANAGER)
    if payload.client_id:
        active_client(db, payload.client_id)
    data = payload.model_dump()
    if not data["is_billable"]:
        data["hourly_rate"] = 0
    project = Project(**data)
    db.add(project)
    db.flush()
    audit(db, actor.id, "project.created", "project", project.id)
    db.commit()
    db.refresh(project)
    return project


def update_project(db: Session, actor: User, project_id: int, payload: ProjectUpdate) -> Project:
    project = project_by_id(db, actor, project_id, lock=True)
    data = payload.model_dump(exclude_unset=True)
    if actor.role == UserRole.MANAGER and {"manager_id", "client_id"} & data.keys():
        raise HTTPException(403, "Only administrators may change project ownership or client")
    final_manager = data.get("manager_id", project.manager_id)
    final_client = data.get("client_id", project.client_id)
    final_status = data.get("status", project.status)
    if "manager_id" in data or final_status in (ProjectStatus.ACTIVE, ProjectStatus.ON_HOLD):
        require_active_role(db, final_manager, UserRole.MANAGER)
    if final_client and ("client_id" in data or final_status in (ProjectStatus.ACTIVE, ProjectStatus.ON_HOLD)):
        active_client(db, final_client)
    start = data.get("start_date", project.start_date)
    end = data.get("end_date", project.end_date)
    if start and end and end < start:
        raise HTTPException(422, "End date cannot precede start date")
    if not data.get("is_billable", project.is_billable):
        data["hourly_rate"] = 0
    for name, value in data.items():
        setattr(project, name, value)
    audit(db, actor.id, "project.updated", "project", project.id)
    db.commit()
    db.refresh(project)
    return project


def task_by_id(db: Session, actor: User, project_id: int, task_id: int, *, lock: bool = False) -> Task:
    project_by_id(db, actor, project_id, lock=lock)
    stmt = select(Task).where(Task.project_id == project_id, Task.id == task_id)
    if actor.role == UserRole.EMPLOYEE:
        stmt = stmt.where(Task.is_active.is_(True))
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    task = db.scalar(stmt)
    if task is None:
        raise HTTPException(404, "Task not found")
    return task


def list_tasks(db: Session, actor: User, project_id: int, *, page: int, page_size: int):
    project_by_id(db, actor, project_id)
    stmt = select(Task).where(Task.project_id == project_id).order_by(Task.id)
    if actor.role == UserRole.EMPLOYEE:
        stmt = stmt.where(Task.is_active.is_(True))
    return page_query(db, stmt, page, page_size)


def create_task(db: Session, actor: User, project_id: int, payload: TaskCreate) -> Task:
    project = project_by_id(db, actor, project_id, lock=True)
    if project.status != ProjectStatus.ACTIVE:
        raise HTTPException(409, "Tasks may be created only on active projects")
    task = Task(project_id=project_id, **payload.model_dump())
    db.add(task)
    db.flush()
    audit(db, actor.id, "task.created", "task", task.id)
    db.commit()
    db.refresh(task)
    return task


def update_task(db: Session, actor: User, project_id: int, task_id: int, payload: TaskUpdate) -> Task:
    task = task_by_id(db, actor, project_id, task_id, lock=True)
    for name, value in payload.model_dump(exclude_unset=True).items():
        setattr(task, name, value)
    audit(db, actor.id, "task.updated", "task", task.id)
    db.commit()
    db.refresh(task)
    return task


def assignment_out(assignment: ProjectAssignment) -> AssignmentOut:
    return AssignmentOut(
        project_id=assignment.project_id,
        employee_id=assignment.employee_id,
        employee_name=assignment.employee.full_name,
        is_active=assignment.is_active,
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
    )


def list_assignments(db: Session, actor: User, project_id: int, *, page: int, page_size: int):
    project_by_id(db, actor, project_id)
    rows, total = page_query(
        db, select(ProjectAssignment).where(ProjectAssignment.project_id == project_id)
        .options(joinedload(ProjectAssignment.employee)).order_by(ProjectAssignment.employee_id),
        page, page_size,
    )
    return [assignment_out(row) for row in rows], total


def set_assignment(db: Session, actor: User, project_id: int, employee_id: int, active: bool):
    project = project_by_id(db, actor, project_id, lock=True)
    if active:
        if project.status != ProjectStatus.ACTIVE:
            raise HTTPException(409, "Assignments require an active project")
        employee = require_active_role(db, employee_id, UserRole.EMPLOYEE)
        if actor.role == UserRole.MANAGER and employee.manager_id != actor.id:
            raise HTTPException(403, "Managers may assign only their direct reports")
    if not active and db.get(ProjectAssignment, (project_id, employee_id)) is None:
        raise HTTPException(404, "Assignment not found")
    assignment = db.scalar(select(ProjectAssignment).where(
        ProjectAssignment.project_id == project_id,
        ProjectAssignment.employee_id == employee_id,
    ).with_for_update().execution_options(populate_existing=True))
    if assignment is None:
        assignment = ProjectAssignment(project_id=project_id, employee_id=employee_id, is_active=True)
        db.add(assignment)
    else:
        assignment.is_active = active
    db.flush()
    audit(db, actor.id, "assignment.activated" if active else "assignment.deactivated", "project", project_id)
    db.commit()
    db.refresh(assignment)
    return assignment_out(assignment)
