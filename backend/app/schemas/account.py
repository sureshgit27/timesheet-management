import re

from pydantic import EmailStr, Field, SecretStr, field_validator

from app.schemas.common import InputModel, Name150
from app.schemas.user import validate_password


class ForgotPasswordRequest(InputModel):
    email: EmailStr = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.casefold()


class ResetPasswordRequest(InputModel):
    token: SecretStr
    new_password: SecretStr

    @field_validator("token")
    @classmethod
    def check_token(cls, token: SecretStr) -> SecretStr:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token.get_secret_value()):
            raise ValueError("Invalid reset token")
        return token

    @field_validator("new_password")
    @classmethod
    def password_policy(cls, value: SecretStr) -> SecretStr:
        return validate_password(value)


class ChangePasswordRequest(InputModel):
    current_password: SecretStr
    new_password: SecretStr

    @field_validator("current_password")
    @classmethod
    def old_policy(cls, value: SecretStr) -> SecretStr:
        return validate_password(value, minimum=1)

    @field_validator("new_password")
    @classmethod
    def new_policy(cls, value: SecretStr) -> SecretStr:
        return validate_password(value)


class ProfileUpdate(InputModel):
    full_name: Name150
