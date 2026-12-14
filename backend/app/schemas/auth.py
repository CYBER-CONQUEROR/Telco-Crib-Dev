from typing import Annotated, Literal

from email_validator import EmailNotValidError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.utils.credentials import normalize_email


class LoginRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    email: Annotated[str, Field(min_length=1, max_length=320)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        try:
            return normalize_email(value)
        except EmailNotValidError:
            raise ValueError("Invalid email address.") from None


class UserProfile(BaseModel):
    bank_id: str
    bank_name: str
    email: str
    status: str


class LoginResponse(BaseModel):
    success: Literal[True] = True
    message: Literal["Login successful"] = "Login successful"
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserProfile
