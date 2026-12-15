import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from maitre_api.application.ports.token_validator import Principal
from maitre_api.main import app
from maitre_api.presentation.http.auth import get_current_user, settings

client = TestClient(app)
payload = {"username": "ana", "password": "temporary-test", "role": "waiter"}


@pytest.fixture
def operator(monkeypatch):
    def sign_in(role):
        monkeypatch.setitem(
            app.dependency_overrides,
            get_current_user,
            lambda: Principal("operator", frozenset({role})),
        )

    sign_in("admin")
    monkeypatch.setattr(
        settings, "oauth_issuer", "https://id.example.org/realms/maitre"
    )
    monkeypatch.setattr(settings, "keycloak_creator_secret", SecretStr("test-secret"))
    return sign_in


@pytest.fixture
def keycloak(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "service-token"})
        return httpx.Response(
            201, headers={"Location": f"https://id.example.org/users/{uuid4()}"}
        )

    original = httpx.Client
    monkeypatch.setattr(
        "maitre_api.infrastructure.security.user_creator.httpx.Client",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )
    return requests


@pytest.mark.parametrize("role", ["admin", "cashier", "waiter"])
def test_admin_creates_user_in_single_group(operator, keycloak, role):
    response = client.post("/users", json=payload | {"role": role})
    assert response.status_code == 201
    assert response.json()["role"] == role
    assert response.json()["id"]
    assert "password" not in response.text
    token, create = keycloak
    assert b"grant_type=client_credentials" in token.content
    assert create.headers["authorization"] == "Bearer service-token"
    assert create.url.path == "/admin/realms/maitre/users"
    body = json.loads(create.content)
    assert body["groups"] == [f"/maitre-{role}"]
    assert body["credentials"][0]["temporary"] is False
    assert "email" not in body
    assert "email" not in response.json()


def test_create_user_with_email(operator, keycloak):
    response = client.post("/users", json=payload | {"email": "ana@EXAMPLE.org"})
    assert response.status_code == 201
    assert response.json()["email"] == "ana@example.org"
    body = json.loads(keycloak[1].content)
    assert body["email"] == "ana@example.org"
    assert "emailVerified" not in body


@pytest.mark.parametrize("role", ["cashier", "waiter"])
def test_only_admin_can_create(operator, keycloak, role):
    operator(role)
    assert client.post("/users", json=payload).status_code == 403
    assert not keycloak


@pytest.mark.parametrize(
    "body",
    [
        payload | {"email": "invalid"},
        payload | {"emailVerified": True},
        payload | {"role": "realm-admin"},
        payload | {"groups": ["/maitre-admin"]},
        {"username": "ana", "password": "temporary-test"},
    ],
)
def test_reject_invalid_input_without_echoing_secrets(operator, keycloak, body):
    response = client.post("/users", json=body)
    assert response.status_code == 422
    assert payload["password"] not in response.text
    assert not keycloak


@pytest.mark.parametrize(
    ("upstream", "status"),
    [(409, 409), (400, 400), (403, 503), (500, 503), (201, 503), (204, 503)],
)
def test_provider_errors(operator, monkeypatch, upstream, status, caplog):
    def post(self, url, **kwargs):
        if url.endswith("/token"):
            return httpx.Response(
                200, json={"access_token": "test"}, request=httpx.Request("POST", url)
            )
        return httpx.Response(
            upstream, text="internal details", request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    response = client.request("POST", "/users", json=payload)
    assert response.status_code == status
    assert "internal details" not in response.text
    if upstream in (201, 204):
        assert "Unexpected Keycloak creation response" in caplog.text
    elif status == 503:
        assert f"user creation failed (HTTP {upstream})" in caplog.text
    for value in ("internal details", "test-secret", payload["password"]):
        assert value not in caplog.text


def test_unconfigured(operator, monkeypatch):
    monkeypatch.setattr(settings, "keycloak_creator_secret", None)
    assert client.post("/users", json=payload).status_code == 503


def test_unreachable(operator, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ConnectTimeout("private details")

    monkeypatch.setattr(httpx.Client, "post", timeout)
    assert client.request("POST", "/users", json=payload).status_code == 503


def test_service_token_denied_is_distinct_from_caller_permissions(
    operator, monkeypatch, caplog
):
    def denied(self, url, **kwargs):
        return httpx.Response(401, text="sensitive", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", denied)
    response = client.request("POST", "/users", json=payload)
    assert response.status_code == 503
    assert "service token failed (HTTP 401)" in caplog.text
    assert "sensitive" not in caplog.text + response.text
