from datetime import datetime

from pydantic import EmailStr, Field, PositiveInt, SecretStr, field_validator, model_validator

from app.models import UserRole
from app.schemas.common import InputModel, OutputModel, Name150


def validate_password(password: SecretStr, *, minimum: int = 12) -> SecretStr:
    value = password.get_secret_value()
    if len(value) < minimum or len(value.encode("utf-8")) > 72:
        raise ValueError(f"Password must contain at least {minimum} characters and at most 72 UTF-8 bytes")
    return password


class RegisterRequest(InputModel):
    full_name: Name150
    email: EmailStr = Field(max_length=254)
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.casefold()

    @field_validator("password")
    @classmethod
    def password_policy(cls, value: SecretStr) -> SecretStr:
        return validate_password(value)


class LoginRequest(InputModel):
    email: EmailStr = Field(max_length=254)
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.casefold()

    @field_validator("password")
    @classmethod
    def password_policy(cls, value: SecretStr) -> SecretStr:
        return validate_password(value, minimum=1)


class AdminUserCreate(RegisterRequest):
    role: UserRole = UserRole.EMPLOYEE
    manager_id: PositiveInt | None = None

    @model_validator(mode="after")
    def employee_manager_only(self):
        if self.manager_id is not None and self.role != UserRole.EMPLOYEE:
            raise ValueError("Only employees have a reporting manager")
        return self


class UserUpdate(InputModel):
    full_name: Name150 | None = None
    email: EmailStr | None = Field(default=None, max_length=254)
    manager_id: PositiveInt | None = None
    is_active: bool | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        return value.casefold() if value else value

    @model_validator(mode="after")
    def no_required_nulls(self):
        for field in ("full_name", "email", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class UserOut(OutputModel):
    id: int
    full_name: str
    email: EmailStr
    role: UserRole
    manager_id: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class TokenResponse(OutputModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    csrf_token: str
    user: UserOut
