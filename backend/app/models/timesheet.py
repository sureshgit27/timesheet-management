from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, Numeric, SmallInteger,
    String, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, ID_TYPE, MYSQL_OPTIONS, TimestampMixin
from app.models.enums import ApprovalAction, TimesheetStatus, enum_column
from app.models.project import ProjectAssignment, Task
from app.models.user import User


class Timesheet(TimestampMixin, Base):
    __tablename__ = "timesheets"
    __table_args__ = (
        UniqueConstraint("employee_id", "week_start"),
        UniqueConstraint("id", "employee_id"),
        CheckConstraint("WEEKDAY(week_start) = 0", name="monday_start"),
        CheckConstraint(
            "(status = 'draft' AND submitted_at IS NULL AND reviewed_at IS NULL)"
            " OR (status = 'submitted' AND submitted_at IS NOT NULL"
            " AND reviewed_at IS NULL)"
            " OR (status IN ('approved', 'rejected') AND submitted_at IS NOT NULL"
            " AND reviewed_at IS NOT NULL AND reviewed_at >= submitted_at)",
            name="status_dates",
        ),
        Index("ix_timesheets_approver_status_week", "approver_id", "status", "week_start"),
        Index("ix_timesheets_status_week", "status", "week_start"),
        Index("ix_timesheets_week_status", "week_start", "status"),
        Index("ix_timesheets_approver_week_status", "approver_id", "week_start", "status"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Assigned at submission, preserving the responsible team manager.
    approver_id: Mapped[int | None] = mapped_column(
        ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT")
    )
    week_start: Mapped[date] = mapped_column(Date(), nullable=False)
    status: Mapped[TimesheetStatus] = mapped_column(
        enum_column(TimesheetStatus, "timesheet_status"),
        default=TimesheetStatus.DRAFT, server_default=TimesheetStatus.DRAFT.value,
        nullable=False,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime())

    employee: Mapped[User] = relationship(foreign_keys=[employee_id])
    approver: Mapped[User | None] = relationship(foreign_keys=[approver_id])
    entries: Mapped[list[TimesheetEntry]] = relationship(
        back_populates="timesheet", passive_deletes="all"
    )
    approval_events: Mapped[list[ApprovalEvent]] = relationship(
        back_populates="timesheet", passive_deletes="all",
        order_by="ApprovalEvent.id",
    )


class TimesheetEntry(TimestampMixin, Base):
    __tablename__ = "timesheet_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["timesheet_id", "employee_id"],
            ["timesheets.id", "timesheets.employee_id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["task_id", "project_id"],
            ["tasks.id", "tasks.project_id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["project_id", "employee_id"],
            ["project_assignments.project_id", "project_assignments.employee_id"],
            ondelete="RESTRICT"
        ),
        UniqueConstraint("timesheet_id", "project_id", "task_id", "day_index"),
        CheckConstraint("day_index >= 0 AND day_index <= 6", name="valid_day"),
        CheckConstraint("hours > 0 AND hours <= 24", name="valid_hours"),
        CheckConstraint("hourly_rate >= 0", name="nonnegative_rate"),
        Index("ix_entries_timesheet_employee", "timesheet_id", "employee_id"),
        Index("ix_entries_task_project", "task_id", "project_id"),
        Index("ix_entries_project_employee", "project_id", "employee_id"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    timesheet_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    employee_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    project_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    task_id: Mapped[int] = mapped_column(ID_TYPE, nullable=False)
    day_index: Mapped[int] = mapped_column(SmallInteger(), nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(2000))
    # Explicit snapshots, populated by the service, never supplied by clients.
    is_billable: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    timesheet: Mapped[Timesheet] = relationship(back_populates="entries")
    task: Mapped[Task] = relationship(viewonly=True)
    assignment: Mapped[ProjectAssignment] = relationship(viewonly=True)


class ApprovalEvent(Base):
    __tablename__ = "approval_events"
    __table_args__ = (
        CheckConstraint(
            "action <> 'rejected' OR (comment IS NOT NULL AND "
            "length(trim(comment)) > 0)", name="rejection_comment"
        ),
        Index("ix_approval_events_timesheet_id", "timesheet_id", "id"),
        Index("ix_approval_events_actor_id", "actor_id"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True)
    timesheet_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("timesheets.id", ondelete="RESTRICT"), nullable=False
    )
    actor_id: Mapped[int] = mapped_column(
        ID_TYPE, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[ApprovalAction] = mapped_column(
        enum_column(ApprovalAction, "approval_action"), nullable=False
    )
    comment: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(), server_default=func.current_timestamp(), nullable=False
    )
    timesheet: Mapped[Timesheet] = relationship(back_populates="approval_events")
    actor: Mapped[User] = relationship()
