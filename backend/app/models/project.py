from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index,
    Numeric, String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, ID_TYPE, MYSQL_OPTIONS, TimestampMixin
from app.models.client import Client
from app.models.enums import ProjectStatus, enum_column
from app.models.user import User


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("hourly_rate >= 0", name="nonnegative_rate"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="valid_dates",
        ),
        Index("ix_projects_client_id", "client_id"),
        Index("ix_projects_manager_status", "manager_id", "status"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text())
    # Internal projects may have no external client.
    client_id: Mapped[int | None] = mapped_column(
        ID_TYPE, ForeignKey("clients.id", ondelete="RESTRICT")
    )
    manager_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    is_billable: Mapped[bool] = mapped_column(
        Boolean(), default=True, server_default=text("1"), nullable=False
    )
    hourly_rate: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("0.00"),
        server_default=text("0.00"), nullable=False,
    )
    status: Mapped[ProjectStatus] = mapped_column(
        enum_column(ProjectStatus, "project_status"),
        default=ProjectStatus.ACTIVE, server_default=ProjectStatus.ACTIVE.value,
        nullable=False,
    )
    start_date: Mapped[date | None] = mapped_column(Date())
    end_date: Mapped[date | None] = mapped_column(Date())

    client: Mapped[Client | None] = relationship()
    manager: Mapped[User] = relationship()
    tasks: Mapped[list[Task]] = relationship(
        back_populates="project", passive_deletes="all"
    )


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("project_id", "name"),
        # Required referenced candidate key for the composite entry FK.
        UniqueConstraint("id", "project_id"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text())
    is_active: Mapped[bool] = mapped_column(
        Boolean(), default=True, server_default=text("1"), nullable=False
    )

    project: Mapped[Project] = relationship(back_populates="tasks")


class ProjectAssignment(TimestampMixin, Base):
    __tablename__ = "project_assignments"
    __table_args__ = (
        Index("ix_assignments_employee_active", "employee_id", "is_active"),
        MYSQL_OPTIONS,
    )

    # Keep inactive assignments so existing timesheet entries retain their FK.
    project_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("projects.id", ondelete="RESTRICT"), primary_key=True
    )
    employee_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean(), default=True, server_default=text("1"), nullable=False
    )
    project: Mapped[Project] = relationship()
    employee: Mapped[User] = relationship()
