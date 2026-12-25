"""Domain values persisted using their lowercase string values."""
from enum import Enum as PythonEnum

from sqlalchemy import Enum


class UserRole(str, PythonEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    EMPLOYEE = "employee"


class ProjectStatus(str, PythonEnum):
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class TimesheetStatus(str, PythonEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalAction(str, PythonEnum):
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


def enum_column(enum_class: type[PythonEnum], name: str) -> Enum:
    return Enum(
        enum_class,
        values_callable=lambda cls: [member.value for member in cls],
        name=name,
        validate_strings=True,
        native_enum=True,
        create_constraint=True,
    )
