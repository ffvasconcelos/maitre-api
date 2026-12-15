"""Provision the local development realm and staff groups."""

import os
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import load_dotenv, set_key

REALM = "/admin/realms/maitre"
REDIRECTS = {
    "maitre-bruno": "http://localhost:3000/callback",
    "maitre-swagger": "http://127.0.0.1:8000/docs/oauth2-redirect",
}


def migrate_staff_v1(client: httpx.Client, client_id: str) -> None:
    """Add staff roles and groups without changing existing user assignments."""
    resource = "/clients/" + client_id

    def get(path):
        return client.get(REALM + path).raise_for_status().json()

    def create(path, data):
        client.post(REALM + path, json=data).raise_for_status()

    existing = {role["name"] for role in get(resource + "/roles")}
    for role in ("waiter", "cashier", "admin"):
        if role not in existing:
            create(resource + "/roles", {"name": role})
            print("Created client role", role)
        group = f"maitre-{role}"
        groups = get(f"/groups?search={group}")
        match = next((g for g in groups if g["path"] == f"/{group}"), None)
        if match is None:
            response = client.post(REALM + "/groups", json={"name": group})
            response.raise_for_status()
            gid = response.headers["Location"].rsplit("/", 1)[-1]
            create(
                f"/groups/{gid}/role-mappings/clients/{client_id}",
                [get(f"{resource}/roles/{role}")],
            )
            print("Created staff group", group)
        else:
            mapping = f"/groups/{match['id']}/role-mappings/clients/{client_id}"
            if {r["name"] for r in get(mapping)} != {role}:
                raise RuntimeError(f"Review existing group /{group} before use")


def provision(client: httpx.Client) -> None:
    def get(path):
        return client.get(REALM + path).raise_for_status().json()

    def create(path, data):
        client.post("/admin/realms" + path, json=data).raise_for_status()

    if client.get(REALM).status_code == 404:
        create("", {"realm": "maitre", "enabled": True})

    for name in ["maitre-api", *REDIRECTS]:
        path = f"/clients?clientId={name}"
        if not get(path):
            redirect = REDIRECTS.get(name)
            create(
                "/maitre/clients",
                {
                    "clientId": name,
                    "protocol": "openid-connect",
                    "bearerOnly": not redirect,
                    "publicClient": bool(redirect),
                    "standardFlowEnabled": bool(redirect),
                    "directAccessGrantsEnabled": False,
                    "redirectUris": [redirect] if redirect else [],
                    "webOrigins": ["+"] if redirect else [],
                    "attributes": {"pkce.code.challenge.method": "S256"}
                    if redirect
                    else {},
                },
            )
        entry = get(path)[0]
        resource = "/clients/" + entry["id"]
        if name == "maitre-api":
            migrate_staff_v1(client, entry["id"])
            continue

        if not entry["publicClient"] or REDIRECTS[name] not in entry["redirectUris"]:
            raise RuntimeError(f"Check public client and redirect URI for {name}")
        attributes = entry.setdefault("attributes", {})
        if attributes.get("pkce.code.challenge.method") != "S256":
            attributes["pkce.code.challenge.method"] = "S256"
            client.put(REALM + resource, json=entry).raise_for_status()
            print("Enabled S256 for", name)
        if not any(
            mapper["protocolMapper"] == "oidc-audience-mapper"
            and "maitre-api"
            in (
                mapper["config"].get("included.client.audience"),
                mapper["config"].get("included.custom.audience"),
            )
            and mapper["config"].get("access.token.claim") == "true"
            for mapper in entry.get("protocolMappers", [])
        ):
            create(
                "/maitre" + resource + "/protocol-mappers/models",
                {
                    "name": "maitre-api-access-token",
                    "protocol": "openid-connect",
                    "protocolMapper": "oidc-audience-mapper",
                    "config": {
                        "included.client.audience": "maitre-api",
                        "access.token.claim": "true",
                        "id.token.claim": "false",
                    },
                },
            )
            print("Added API audience for", name)


def provision_user_creator(client: httpx.Client, env_path: Path) -> None:
    """Keep the service account secret on the API host only."""
    name = "maitre-user-creator"
    path = f"{REALM}/clients"
    existing = client.get(path, params={"clientId": name}).raise_for_status().json()
    if not existing:
        secret = uuid4().hex + uuid4().hex
        response = client.post(
            path,
            json={
                "clientId": name,
                "secret": secret,
                "publicClient": False,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "serviceAccountsEnabled": True,
                "attributes": {"maitre.provisioned": "true"},
            },
        ).raise_for_status()
        cid = response.headers["Location"].rsplit("/", 1)[-1]
    else:
        entry = existing[0]
        if (
            entry.get("attributes", {}).get("maitre.provisioned") != "true"
            or entry["publicClient"]
            or not entry["serviceAccountsEnabled"]
            or entry["standardFlowEnabled"]
            or entry["directAccessGrantsEnabled"]
        ):
            raise RuntimeError("Review the existing maitre-user-creator client")
        cid = entry["id"]
        secret = (
            client.get(f"{path}/{cid}/client-secret").raise_for_status().json()["value"]
        )

    account = client.get(f"{path}/{cid}/service-account-user").raise_for_status().json()
    management = (
        client.get(path, params={"clientId": "realm-management"})
        .raise_for_status()
        .json()[0]["id"]
    )
    role = (
        client.get(f"{path}/{management}/roles/manage-users").raise_for_status().json()
    )
    mapping = f"{REALM}/users/{account['id']}/role-mappings/clients/{management}"
    client.post(mapping, json=[role]).raise_for_status()
    env_path.touch(mode=0o600, exist_ok=True)
    env_path.chmod(0o600)
    set_key(env_path, "KEYCLOAK_CREATOR_SECRET", secret)
    print("Configured the local user creation service account.")


if __name__ == "__main__":
    load_dotenv()
    with httpx.Client(base_url="http://127.0.0.1:8080", trust_env=False) as client:
        response = client.post(
            "/realms/master/protocol/openid-connect/token",
            data={
                "client_id": "admin-cli",
                "grant_type": "password",
                "username": os.environ["KEYCLOAK_ADMIN"],
                "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"],
            },
        ).raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        provision(client)
        provision_user_creator(client, Path(__file__).resolve().parents[1] / ".env")
        print("Local maitre realm configured.")
