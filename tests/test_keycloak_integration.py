"""Exercise the real Keycloak version in Compose, never the developer realm."""

import base64
import hashlib
import html
import re
import secrets
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from pydantic import SecretStr
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy

from maitre_api.main import app
from maitre_api.presentation.http.auth import get_validator, settings
from maitre_api.presentation.http.dependencies import get_db
from scripts.setup_keycloak import REALM, REDIRECTS, provision, provision_user_creator

OIDC = "/realms/maitre/protocol/openid-connect"


@pytest.fixture(scope="module")
def keycloak(tmp_path_factory):
    bootstrap_password = secrets.token_urlsafe(24)
    password = secrets.token_urlsafe(24)
    container = (
        DockerContainer("quay.io/keycloak/keycloak:21.1.1")
        .with_env("KEYCLOAK_ADMIN", "bootstrap")
        .with_env("KEYCLOAK_ADMIN_PASSWORD", bootstrap_password)
        .with_exposed_ports(8080)
        .with_command("start-dev")
        .waiting_for(HttpWaitStrategy(8080, "/realms/master").with_startup_timeout(120))
    )
    with container:
        host = container.get_container_host_ip()
        url = f"http://{host}:{container.get_exposed_port(8080)}"
        with httpx.Client(base_url=url, trust_env=False, timeout=15) as admin:
            token = (
                admin.post(
                    "/realms/master/protocol/openid-connect/token",
                    data=dict(
                        client_id="admin-cli",
                        grant_type="password",
                        username="bootstrap",
                        password=bootstrap_password,
                    ),
                )
                .raise_for_status()
                .json()
            )
            admin.headers["Authorization"] = "Bearer " + token["access_token"]
            # Simulate a pre-migration realm with a direct admin grant.
            admin.post(
                "/admin/realms", json={"realm": "maitre", "enabled": True}
            ).raise_for_status()
            client_id = (
                admin.post(
                    REALM + "/clients",
                    json={"clientId": "maitre-api", "bearerOnly": True},
                )
                .raise_for_status()
                .headers["Location"]
                .split("/")[-1]
            )
            roles = f"{REALM}/clients/{client_id}/roles"
            admin.post(roles, json={"name": "admin"}).raise_for_status()
            role = admin.get(roles + "/admin").raise_for_status().json()
            user_id = (
                admin.post(
                    REALM + "/users",
                    json={
                        "username": "operator",
                        "enabled": True,
                        "credentials": [
                            {"type": "password", "value": password, "temporary": False}
                        ],
                    },
                )
                .raise_for_status()
                .headers["Location"]
                .split("/")[-1]
            )
            mapping = f"{REALM}/users/{user_id}/role-mappings/clients/{client_id}"
            admin.post(mapping, json=[role]).raise_for_status()
            env = tmp_path_factory.mktemp("keycloak") / ".env"
            for _ in range(2):
                provision(admin)
                provision_user_creator(admin, env)
                assert [r["id"] for r in admin.get(mapping).json()] == [role["id"]]
            secret = dotenv_values(env)["KEYCLOAK_CREATOR_SECRET"]
        yield url, password, SecretStr(secret)


def login(client, client_id, username, password):
    redirect = REDIRECTS[client_id]
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    page = client.get(
        OIDC + "/auth",
        params=dict(
            client_id=client_id,
            response_type="code",
            scope="openid profile email",
            redirect_uri=redirect,
            code_challenge=challenge,
            code_challenge_method="S256",
        ),
    ).raise_for_status()
    action = html.unescape(re.search(r'<form[^>]*action="([^"]+)"', page.text)[1])
    assert action.startswith(str(client.base_url).rstrip("/") + "/")
    response = client.post(action, data=dict(username=username, password=password))
    if response.status_code == 200:
        assert "kc-login" in response.text
        return None
    location = response.headers["Location"]
    assert location.startswith(redirect + "?")
    code = parse_qs(urlparse(location).query)["code"][0]
    return (
        client.post(
            OIDC + "/token",
            data=dict(
                client_id=client_id,
                grant_type="authorization_code",
                code=code,
                code_verifier=verifier,
                redirect_uri=redirect,
            ),
        )
        .raise_for_status()
        .json()
    )


def bearer(tokens):
    return {"Authorization": "Bearer " + tokens["access_token"]}


@pytest.fixture
def api(keycloak, monkeypatch):
    url, _, secret = keycloak
    monkeypatch.setattr(settings, "oauth_issuer", url + "/realms/maitre")
    monkeypatch.setattr(settings, "oauth_audience", "maitre-api")
    monkeypatch.setattr(settings, "oauth_jwks_url", None)
    monkeypatch.setattr(settings, "keycloak_creator_secret", secret)
    get_validator.cache_clear()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        get_validator.cache_clear()


def test_migrated_login_refresh_and_logout(keycloak, api):
    url, password, _ = keycloak
    with httpx.Client(base_url=url, trust_env=False) as browser:
        client_id = "maitre-swagger"
        assert login(browser, client_id, "operator", "wrong-password") is None
        tokens = login(browser, client_id, "operator", password)
        assert api.get("/users/me", headers=bearer(tokens)).json()["roles"] == ["admin"]
        # Advance only the JWT verifier clock, leaving Keycloak's session alive.
        with patch("jwt.api_jwt.datetime") as clock:
            clock.now.return_value = datetime.now(UTC) + timedelta(
                seconds=tokens["expires_in"] + 1
            )
            assert api.get("/users/me", headers=bearer(tokens)).status_code == 401
        refresh = dict(
            client_id=client_id,
            grant_type="refresh_token",
            refresh_token=tokens["refresh_token"],
        )
        renewed = browser.post(OIDC + "/token", data=refresh).raise_for_status().json()
        assert api.get("/users/me", headers=bearer(renewed)).status_code == 200
        refresh["refresh_token"] = renewed["refresh_token"]
        browser.post(
            OIDC + "/logout",
            data={"client_id": client_id, "refresh_token": refresh["refresh_token"]},
        ).raise_for_status()
        assert (
            browser.post(OIDC + "/token", data=refresh).json()["error"]
            == "invalid_grant"
        )


@pytest.mark.parametrize("role", ["waiter", "cashier", "admin"])
def test_create_and_login_with_inherited_role(
    keycloak, api, role, integration_session_factory, monkeypatch
):
    def isolated_db():
        with integration_session_factory() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated_db)
    url, password, _ = keycloak
    with httpx.Client(base_url=url, trust_env=False) as browser:
        tokens = login(browser, "maitre-bruno", "operator", password)
        assert browser.get(REALM + "/users", headers=bearer(tokens)).status_code == 403
    data = dict(
        username=role,
        email=f"{role}@example.org",
        role=role,
        password=secrets.token_urlsafe(24),
    )
    created = api.post("/users", headers=bearer(tokens), json=data)
    assert created.status_code == 201
    assert api.post("/users", headers=bearer(tokens), json=data).status_code == 409
    with httpx.Client(base_url=url, trust_env=False) as browser:
        staff = login(browser, "maitre-bruno", role, data["password"])
        profile = api.get("/users/me", headers=bearer(staff)).json()
        assert profile["id"] == created.json()["id"]
        assert profile["roles"] == [role]
        assert profile["email"] == data["email"]
        if role != "admin":
            assert (
                api.post("/users", headers=bearer(staff), json=data).status_code == 403
            )
    check_restaurant_permissions(api, bearer(tokens), bearer(staff), role)


def check_restaurant_permissions(api, admin, staff, role):
    # Use valid bodies for denied operations so a 422 cannot hide missing checks.
    product = {"name": "Coffee", "price": "3.50"}
    table = {"number": uuid4().int % 1_000_000_000 + 1, "capacity": 4}
    for path, data in [("/products", product), ("/tables", table)]:
        if role != "admin":
            assert api.post(path, headers=staff, json=data).status_code == 403
        response = api.post(
            path, headers=staff if role == "admin" else admin, json=data
        )
        assert response.status_code == 201
        data["id"] = response.json()["id"]
        assert api.get(path, headers=staff).status_code == 200
        assert api.get(f"{path}/{data['id']}", headers=staff).status_code == 200

    by_number = f"/tables/by_number/{table['number']}"
    assert api.get(by_number, headers=staff).json()["id"] == table["id"]
    items = [{"product_id": product["id"], "quantity": 1}]
    for action in ("close", "cancel"):
        result = api.post(
            "/orders", headers=staff, json={"table_id": table["id"], "items": items}
        )
        assert result.status_code == 201
        order = f"/orders/{result.json()['id']}"
        assert api.get("/orders", headers=staff).status_code == 200
        assert api.get(order, headers=staff).status_code == 200
        assert api.post(order + "/items", headers=staff, json=items).status_code == 201
        transition = f"{order}/{action}"
        if role == "waiter":
            assert api.post(transition, headers=staff).status_code == 403
            assert api.post(transition, headers=admin).status_code == 200
        else:
            assert api.post(transition, headers=staff).status_code == 200
