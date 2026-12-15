from maitre_api.application.ports.identity_provider import IdentityProvider
from maitre_api.application.schemas.user import UserCreate, UserCreated


class UserService:
    def __init__(self, provider: IdentityProvider):
        self.provider = provider

    def create(self, user: UserCreate) -> UserCreated:
        user_id = self.provider.create_user(user)
        return UserCreated(
            id=user_id, username=user.username, email=user.email, role=user.role
        )
