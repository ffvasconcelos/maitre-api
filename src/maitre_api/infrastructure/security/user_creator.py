import httpx

from maitre_api.application.ports.token_validator import IdentityProviderUnavailable
from maitre_api.application.schemas.user import UserCreate
from maitre_api.config import Settings


class UserConflict(Exception):
    pass


class InvalidUser(Exception):
    pass


def create_keycloak_user(user: UserCreate, settings: Settings) -> str:
    secret = settings.keycloak_creator_secret
    host, separator, realm = settings.oauth_issuer.rpartition("/realms/")
    if not secret or not separator or not realm:
        raise IdentityProviderUnavailable

    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            token = (
                client.post(
                    f"{settings.oauth_issuer}/protocol/openid-connect/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": "maitre-user-creator",
                        "client_secret": secret.get_secret_value(),
                    },
                )
                .raise_for_status()
                .json()["access_token"]
            )
            response = client.post(
                f"{host}/admin/realms/{realm}/users",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "username": user.username,
                    **user.model_dump(include={"email"}, exclude_none=True),
                    "enabled": True,
                    "groups": [f"/maitre-{user.role}"],
                    "credentials": [
                        {
                            "type": "password",
                            "temporary": False,
                            "value": user.password.get_secret_value(),
                        }
                    ],
                },
            )
            if response.status_code == 409:
                raise UserConflict
            if response.status_code == 400:
                raise InvalidUser
            if response.status_code != 201:
                raise IdentityProviderUnavailable
            return response.headers["Location"].rsplit("/", 1)[-1]
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        raise IdentityProviderUnavailable from exc
