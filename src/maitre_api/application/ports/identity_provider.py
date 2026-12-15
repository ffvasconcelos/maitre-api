from typing import Protocol

from maitre_api.application.schemas.user import UserCreate


class UserConflict(Exception):
    pass


class InvalidUser(Exception):
    pass


class IdentityProvider(Protocol):
    def create_user(self, user: UserCreate) -> str: ...
