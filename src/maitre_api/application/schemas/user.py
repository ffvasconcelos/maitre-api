from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, pattern=r"^\S+$")
    email: EmailStr | None = None
    password: SecretStr = Field(min_length=1)
    role: Literal["waiter", "cashier", "admin"]


class UserCreated(BaseModel):
    id: str
    username: str
    email: EmailStr | None = None
    role: str


class CurrentUserResponse(BaseModel):
    id: str
    username: str | None
    name: str | None
    email: str | None
    email_verified: bool | None
    roles: list[str]
