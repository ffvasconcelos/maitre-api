from time import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError

from maitre_api.config import Settings
from maitre_api.infrastructure.security.jwt_validator import KeycloakTokenValidator
from maitre_api.main import app
from maitre_api.presentation.http.auth import get_validator
from maitre_api.presentation.http.dependencies import get_table_service

client = TestClient(app)
issuer = "https://identity.example.org/realms/test"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def validator(monkeypatch, key):
    validator = KeycloakTokenValidator(
        Settings(oauth_issuer=issuer, oauth_audience="api")
    )
    public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    monkeypatch.setattr(
        validator.jwks, "fetch_data", lambda: {"keys": [dict(public, kid="test")]}
    )
    monkeypatch.setitem(app.dependency_overrides, get_validator, lambda: validator)
    return validator


def headers(key, role="waiter", **changes):
    claims = {
        "sub": "staff",
        "iat": int(time()),
        "exp": int(time()) + 300,
        "iss": issuer,
        "aud": ["api", "account"],
        "typ": "Bearer",
        "resource_access": {"api": {"roles": [role]}},
    }
    token = jwt.encode(
        claims | changes, key, algorithm="RS256", headers={"kid": "test"}
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": 1},
        {"aud": "other"},
        {"iss": "other"},
        {"typ": "ID"},
        {"sub": None},
        {"resource_access": []},
        {"resource_access": {"api": []}},
        {"resource_access": {"api": {"roles": "admin"}}},
    ],
)
def test_invalid_token(validator, key, changes):
    response = client.get("/tables", headers=headers(key, **changes))
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_signature(validator):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert client.get("/tables", headers=headers(other)).status_code == 401


def test_unavailable_keys(validator, key, monkeypatch):
    monkeypatch.setattr(
        validator.jwks, "fetch_data", Mock(side_effect=PyJWKClientConnectionError())
    )
    assert client.get("/tables", headers=headers(key)).status_code == 503


def test_wrong_role_source(validator, key):
    auth = headers(
        key,
        resource_access={"other": {"roles": ["admin"]}},
        realm_access={"roles": ["admin"]},
    )
    assert client.get("/tables", headers=auth).status_code == 403


@pytest.mark.parametrize("role", ["admin", "cashier", "waiter"])
def test_permissions(validator, key, monkeypatch, role):
    service = Mock()
    service.list_tables.return_value = []
    monkeypatch.setitem(app.dependency_overrides, get_table_service, lambda: service)
    auth = headers(key, role)
    assert client.get("/tables", headers=auth).status_code == 200
    # Invalid payloads/UUIDs yield 422 only after the role check passes.
    for path in ["/products", "/tables"]:
        response = client.post(path, headers=auth)
        assert response.status_code == (422 if role == "admin" else 403)
    for action in ["cancel", "close"]:
        response = client.post(f"/orders/invalid/{action}", headers=auth)
        assert response.status_code == (403 if role == "waiter" else 422)
    for path in ["/orders", f"/orders/{uuid4()}/items"]:
        assert client.post(path, headers=auth).status_code == 422


def test_all_business_routes_require_authentication(validator, key):
    no_staff = headers(key, resource_access={"other": {"roles": ["admin"]}})
    schema = client.get("/openapi.json").json()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if path in ("/health", "/health/db"):
                assert "security" not in operation
                continue
            assert operation["security"]
            assert {"401", "403", "503"} <= operation["responses"].keys()
            assert client.request(method, path).status_code == 401
            assert client.request(method, path, headers=no_staff).status_code == 403
    assert (
        client.get("/orders", headers={"Authorization": "Bearer malformed"}).status_code
        == 401
    )


def test_missing_key_id_rejected_before_jwks_lookup(validator, key, monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(validator.jwks, "get_signing_key", lookup)
    token = jwt.encode({}, key, algorithm="RS256")
    response = client.get("/tables", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    lookup.assert_not_called()


@pytest.mark.parametrize("role", ["waiter", "cashier", "admin"])
def test_current_user_returns_only_own_profile(validator, key, role):
    auth = headers(
        key,
        role,
        sub="user-42",
        preferred_username="ana",
        name="Ana Silva",
        email="ana@example.org",
        email_verified=False,
        realm_access={"roles": ["realm-admin"]},
        resource_access={
            "api": {"roles": [role]},
            "realm-management": {"roles": ["manage-users"]},
        },
    )
    response = client.get("/users/me", headers=auth)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": "user-42",
        "username": "ana",
        "name": "Ana Silva",
        "email": "ana@example.org",
        "email_verified": False,
        "roles": [role],
    }


def test_current_user_with_minimal_profile(validator, key):
    auth = headers(key, resource_access={"api": {"roles": ["waiter", "cashier"]}})
    response = client.get("/users/me", headers=auth)
    assert response.status_code == 200
    assert response.json() == {
        "id": "staff",
        "username": None,
        "name": None,
        "email": None,
        "email_verified": None,
        "roles": ["cashier", "waiter"],
    }


def test_current_user_requires_staff_role(validator, key):
    auth = headers(key, resource_access={})
    assert client.get("/users/me", headers=auth).status_code == 403
