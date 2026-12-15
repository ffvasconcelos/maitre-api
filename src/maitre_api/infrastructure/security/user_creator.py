import logging

import httpx

from maitre_api.application.ports.identity_provider import InvalidUser, UserConflict
from maitre_api.application.ports.token_validator import IdentityProviderUnavailable
from maitre_api.application.schemas.user import UserCreate
from maitre_api.config import Settings

logger = logging.getLogger(__name__)


class KeycloakIdentityProvider:
    def __init__(self, settings: Settings):
        self.settings = settings

    def create_user(self, user: UserCreate) -> str:
        secret = self.settings.keycloak_creator_secret
        host, separator, realm = self.settings.oauth_issuer.rpartition("/realms/")
        if not secret or not separator or not realm:
            logger.error("Keycloak user creation requires issuer and client secret")
            raise IdentityProviderUnavailable

        # Never log response bodies or request credentials.
        stage = "service token"
        try:
            with httpx.Client(timeout=5, trust_env=False) as client:
                token = (
                    client.post(
                        f"{self.settings.oauth_issuer}/protocol/openid-connect/token",
                        data={
                            "grant_type": "client_credentials",
                            "client_id": "maitre-user-creator",
                            "client_secret": secret.get_secret_value(),
                        },
                    )
                    .raise_for_status()
                    .json()["access_token"]
                )
                stage = "user creation"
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
                response.raise_for_status()
                user_id = response.headers.get("Location", "").rsplit("/", 1)[-1]
                if response.status_code != 201 or not user_id:
                    logger.error(
                        "Unexpected Keycloak creation response (HTTP %s)",
                        response.status_code,
                    )
                    raise IdentityProviderUnavailable
                return user_id
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Keycloak %s failed (HTTP %s)", stage, exc.response.status_code
            )
            raise IdentityProviderUnavailable from exc
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            logger.error("Keycloak %s failed (%s)", stage, type(exc).__name__)
            raise IdentityProviderUnavailable from exc
