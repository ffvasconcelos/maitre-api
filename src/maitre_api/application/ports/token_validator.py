from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: frozenset[str]
    username: str | None = None
    name: str | None = None
    email: str | None = None
    email_verified: bool | None = None


class InvalidAccessToken(Exception):
    pass


class IdentityProviderUnavailable(Exception):
    pass


class TokenValidator(Protocol):
    def validate(self, token: str) -> Principal: ...
