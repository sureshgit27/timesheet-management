from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import EmailStr, Field, PositiveInt, StringConstraints, model_validator

from app.models import ProjectStatus
from app.schemas.common import InputModel, OutputModel, Name150, Name200, Rate

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
ContactPhone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]


class ClientCreate(InputModel):
    name: Name200
    contact_name: Name150 | None = None
    contact_email: EmailStr | None = Field(default=None, max_length=254)
    contact_phone: ContactPhone | None = None
    notes: Notes | None = None


class ClientUpdate(InputModel):
    name: Name200 | None = None
    contact_name: Name150 | None = None
    contact_email: EmailStr | None = Field(default=None, max_length=254)
    contact_phone: ContactPhone | None = None
    notes: Notes | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def no_required_nulls(self):
        for field in ("name", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ClientOut(OutputModel):
    id: int
    name: str
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    notes: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProjectCreate(InputModel):
    code: Code
    name: Name200
    description: Notes | None = None
    client_id: PositiveInt | None = None
    manager_id: PositiveInt
    is_billable: bool = True
    hourly_rate: Rate = Decimal("0.00")
    status: ProjectStatus = ProjectStatus.ACTIVE
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def valid_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("End date cannot precede start date")
        return self


class ProjectUpdate(InputModel):
    code: Code | None = None
    name: Name200 | None = None
    description: Notes | None = None
    client_id: PositiveInt | None = None
    manager_id: PositiveInt | None = None
    is_billable: bool | None = None
    hourly_rate: Rate | None = None
    status: ProjectStatus | None = None
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def no_required_nulls(self):
        for field in ("code", "name", "manager_id", "is_billable", "hourly_rate", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ProjectOut(OutputModel):
    id: int
    code: str
    name: str
    description: str | None
    client_id: int | None
    client_name: str | None = None
    manager_id: int
    manager_name: str | None = None
    is_billable: bool
    hourly_rate: Decimal | None
    status: ProjectStatus
    start_date: date | None
    end_date: date | None
    created_at: datetime
    updated_at: datetime


class TaskCreate(InputModel):
    name: Name150
    description: Notes | None = None


class TaskUpdate(InputModel):
    name: Name150 | None = None
    description: Notes | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def no_required_nulls(self):
        for field in ("name", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TaskOut(OutputModel):
    id: int
    project_id: int
    name: str
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AssignmentCreate(InputModel):
    employee_id: PositiveInt


class AssignmentOut(OutputModel):
    project_id: int
    employee_id: int
    employee_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
