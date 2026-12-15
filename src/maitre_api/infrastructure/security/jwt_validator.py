import logging

import jwt
from jwt.exceptions import PyJWKClientConnectionError, PyJWKSetError

from maitre_api.application.ports.token_validator import (
    IdentityProviderUnavailable,
    InvalidAccessToken,
    Principal,
)
from maitre_api.config import Settings

logger = logging.getLogger(__name__)


class KeycloakTokenValidator:
    def __init__(self, settings: Settings):
        self.issuer = settings.oauth_issuer
        self.audience = settings.oauth_audience
        self.jwks = jwt.PyJWKClient(
            settings.oauth_jwks_url or f"{self.issuer}/protocol/openid-connect/certs",
            timeout=5,
        )

    def validate(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or not header.get("kid"):
                raise InvalidAccessToken
            key = self.jwks.get_signing_key(header["kid"])
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub", "iss", "aud", "iat"]},
            )
        except (PyJWKClientConnectionError, PyJWKSetError) as exc:
            logger.error("Keycloak signing keys unavailable (%s)", type(exc).__name__)
            raise IdentityProviderUnavailable from exc
        except (jwt.PyJWTError, TypeError, ValueError, OverflowError) as exc:
            raise InvalidAccessToken from exc

        # Keycloak ID tokens use "ID" and must never authorize API calls.
        if claims.get("typ") != "Bearer" or not claims["sub"]:
            raise InvalidAccessToken
        resources = claims.get("resource_access", {})
        if not isinstance(resources, dict):
            raise InvalidAccessToken
        client = resources.get(self.audience, {})
        if not isinstance(client, dict):
            raise InvalidAccessToken
        roles = client.get("roles", [])
        if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
            raise InvalidAccessToken

        def text_claim(key: str) -> str | None:
            value = claims.get(key)
            return value if isinstance(value, str) else None

        verified = claims.get("email_verified")
        return Principal(
            subject=claims["sub"],
            roles=frozenset(roles),
            username=text_claim("preferred_username"),
            name=text_claim("name"),
            email=text_claim("email"),
            email_verified=verified if isinstance(verified, bool) else None,
        )
