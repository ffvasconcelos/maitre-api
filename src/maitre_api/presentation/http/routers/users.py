from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from maitre_api.application.ports.token_validator import (
    IdentityProviderUnavailable,
    Principal,
)
from maitre_api.application.schemas.user import (
    CurrentUserResponse,
    UserCreate,
    UserCreated,
)
from maitre_api.infrastructure.security.user_creator import (
    InvalidUser,
    UserConflict,
    create_keycloak_user,
)
from maitre_api.presentation.http.auth import admin, get_current_user, settings

router = APIRouter(prefix="/users", tags=["Users"])


@router.post(
    "",
    dependencies=[admin],
    status_code=201,
    response_model_exclude_none=True,
    responses={409: {"description": "Username or email already exists"}},
)
def create_user(user: UserCreate) -> UserCreated:
    """Create a Keycloak user with one staff role and an optional email."""
    try:
        user_id = create_keycloak_user(user, settings)
    except UserConflict as exc:
        raise HTTPException(409, "Usuário ou e-mail já cadastrado.") from exc
    except InvalidUser as exc:
        raise HTTPException(400, "Verifique o usuário e a política de senhas.") from exc
    except IdentityProviderUnavailable as exc:
        raise HTTPException(503, "Cadastro indisponível no Keycloak.") from exc
    return UserCreated(
        id=user_id, username=user.username, email=user.email, role=user.role
    )


@router.get("/me")
def read_current_user(
    user: Annotated[Principal, Depends(get_current_user)], response: Response
) -> CurrentUserResponse:
    """Return the signed-in user's profile and Maitre roles from the access token."""
    response.headers["Cache-Control"] = "no-store"
    return CurrentUserResponse(
        id=user.subject,
        username=user.username,
        name=user.name,
        email=user.email,
        email_verified=user.email_verified,
        roles=sorted(user.roles),
    )
