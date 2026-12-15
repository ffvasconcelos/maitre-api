from functools import cache
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2AuthorizationCodeBearer

from maitre_api.application.ports.token_validator import (
    IdentityProviderUnavailable,
    InvalidAccessToken,
    Principal,
    TokenValidator,
)
from maitre_api.config import Settings
from maitre_api.infrastructure.security.jwt_validator import KeycloakTokenValidator

settings = Settings()
oidc = f"{settings.oauth_issuer}/protocol/openid-connect"
oauth = OAuth2AuthorizationCodeBearer(
    authorizationUrl=f"{oidc}/auth",
    tokenUrl=f"{oidc}/token",
    scopes={"openid": "OpenID Connect"},
)


@cache
def get_validator() -> TokenValidator:
    return KeycloakTokenValidator(settings)


def get_current_user(
    token: Annotated[str, Depends(oauth)],
    validator: Annotated[TokenValidator, Depends(get_validator)],
) -> Principal:
    try:
        return validator.validate(token)
    except InvalidAccessToken as exc:
        raise HTTPException(
            401, "Token inválido ou expirado.", headers={"WWW-Authenticate": "Bearer"}
        ) from exc
    except IdentityProviderUnavailable as exc:
        raise HTTPException(503, "Autenticação indisponível.") from exc


def require_roles(*roles: str):
    def authorize(user: Annotated[Principal, Depends(get_current_user)]) -> None:
        if user.roles.isdisjoint(roles):
            raise HTTPException(403, "Permissão insuficiente.")

    return Depends(authorize)


staff = require_roles("waiter", "cashier", "admin")
checkout = require_roles("cashier", "admin")
admin = require_roles("admin")
