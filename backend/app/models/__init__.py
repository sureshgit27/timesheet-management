"""Import every model so Alembic sees the complete metadata."""
from app.models.enums import ApprovalAction, ProjectStatus, TimesheetStatus, UserRole
from app.models.user import User
from app.models.client import Client
from app.models.project import Project, ProjectAssignment, Task
from app.models.timesheet import ApprovalEvent, Timesheet, TimesheetEntry
from app.models.auth import RefreshToken
from app.models.audit import AuditLog
from app.models.auth_rate_limit import AuthRateLimit
from app.models.password_reset import PasswordResetToken
from app.models.notification import Notification, NotificationEmailJob

__all__ = [
    "User", "Client", "Project", "ProjectAssignment", "Task",
    "Timesheet", "TimesheetEntry", "ApprovalEvent", "RefreshToken", "AuditLog", "AuthRateLimit", "PasswordResetToken",
    "Notification", "NotificationEmailJob",
    "UserRole", "ProjectStatus", "TimesheetStatus", "ApprovalAction",
]
