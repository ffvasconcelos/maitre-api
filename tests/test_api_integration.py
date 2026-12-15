from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from maitre_api.application.ports.token_validator import Principal
from maitre_api.domain.enums import TableStatus
from maitre_api.domain.exceptions.table import TableNumberAlreadyExists
from maitre_api.infrastructure.database.models.table import Table
from maitre_api.infrastructure.repositories.table_repository import TableRepository
from maitre_api.main import app
from maitre_api.presentation.http.auth import get_current_user
from maitre_api.presentation.http.dependencies import get_db


@pytest.fixture
def database_client(integration_session_factory: sessionmaker[Session]):
    def override_db():
        with integration_session_factory() as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_current_user] = lambda: Principal(
        "test", frozenset({"admin"})
    )
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


@pytest.mark.parametrize("action", ["close", "cancel"])
def test_order_lifecycle_serializes_persisted_entities(
    database_client: TestClient, action: str
) -> None:
    client = database_client
    table_response = client.post(
        "/tables", json={"number": uuid4().int % 1_000_000 + 1, "capacity": 4}
    )
    assert table_response.status_code == 201
    table = table_response.json()
    product_response = client.post("/products", json={"name": "Soup", "price": "8.50"})
    assert product_response.status_code == 201
    product = product_response.json()
    assert product["active"] is True
    assert product["description"] is None

    payload = {
        "table_id": table["id"],
        "items": [{"product_id": product["id"], "quantity": 2}],
    }
    created = client.post("/orders", json=payload)
    assert created.status_code == 201
    order = created.json()
    assert order["table_number"] == table["number"]
    assert order["items"][0]["product_name"] == "Soup"
    assert Decimal(order["items"][0]["subtotal"]) == Decimal("17.00")
    assert client.post("/orders", json=payload).status_code == 409
    assert client.get(f"/orders/{order['id']}").json() == order

    added = client.post(
        f"/orders/{order['id']}/items",
        json=[{"product_id": product["id"], "quantity": 1}],
    )
    assert added.status_code == 201
    assert len(added.json()["items"]) == 2
    listed = client.get("/orders", params={"table_id": table["id"], "status": "Aberto"})
    assert listed.status_code == 200
    assert [entry["id"] for entry in listed.json()["items"]] == [order["id"]]

    finished = client.post(f"/orders/{order['id']}/{action}")
    assert finished.status_code == 200
    assert finished.json()["status"] == (
        "Fechado" if action == "close" else "Cancelado"
    )
    assert client.post(f"/orders/{order['id']}/{action}").status_code == 409
    assert client.post(f"/orders/{order['id']}/items", json=[]).status_code == 409
    freed = client.get(f"/tables/{table['id']}")
    assert freed.json()["status"] == TableStatus.AVAILABLE.value
    assert client.post("/orders", json=payload).status_code == 201


def test_invalid_product_rolls_back_table_occupation(
    database_client: TestClient,
) -> None:
    client = database_client
    created = client.post(
        "/tables", json={"number": uuid4().int % 1_000_000 + 1, "capacity": 4}
    )
    assert created.status_code == 201
    table = created.json()

    rejected = client.post(
        "/orders",
        json={
            "table_id": table["id"],
            "items": [{"product_id": str(uuid4()), "quantity": 1}],
        },
    )

    assert rejected.status_code == 404
    assert rejected.json()["code"] == "product_not_found"
    assert client.get(f"/tables/{table['id']}").json()["status"] == (
        TableStatus.AVAILABLE.value
    )
    assert client.get("/orders", params={"table_id": table["id"]}).json() == {
        "items": [],
        "page": 1,
        "size": 20,
        "total": 0,
    }
    assert (
        client.post("/orders", json={"table_id": table["id"], "items": []}).status_code
        == 201
    )


def test_products_are_paginated_newest_first(database_client: TestClient) -> None:
    client = database_client
    initial = client.get("/products").json()["total"]
    products = []
    for name in ("Tea", "Coffee", "Juice"):
        created = client.post("/products", json={"name": name, "price": "5.00"})
        assert created.status_code == 201
        products.append(created.json())

    first = client.get("/products", params={"size": 2})
    second = client.get("/products", params={"page": 2, "size": 2})

    assert first.status_code == second.status_code == 200
    expected = sorted(
        products,
        key=lambda product: (product["created_at"], product["id"]),
        reverse=True,
    )
    assert first.json() == {
        "items": expected[:2],
        "page": 1,
        "size": 2,
        "total": initial + 3,
    }
    assert second.json()["items"][0] == expected[2]
    assert second.json()["total"] == initial + 3
    assert second.json()["page"] == 2

    past_end = client.get("/products", params={"page": initial + 4, "size": 1})
    assert past_end.status_code == 200
    assert past_end.json() == {
        "items": [],
        "page": initial + 4,
        "size": 1,
        "total": initial + 3,
    }


def test_product_filters_apply_before_pagination(database_client: TestClient) -> None:
    client = database_client
    marker = uuid4().hex
    products = []
    for name, active in (
        (f"{marker} Brew Dark Roast", False),
        (f"{marker} Brew Light Roast", False),
        (f"{marker} Brew Medium Roast", True),
        (f"{marker} Brew Tea", False),
    ):
        created = client.post(
            "/products", json={"name": name, "price": "5.00", "active": active}
        )
        assert created.status_code == 201
        products.append(created.json())

    name = f"{marker[5:]} bReW"
    by_name = client.get("/products", params={"name": name})
    active = client.get("/products", params={"name": name, "active": "true"})
    inactive = client.get(
        "/products", params={"name": name, "active": "false", "page": 2, "size": 1}
    )

    assert by_name.status_code == active.status_code == inactive.status_code == 200
    assert by_name.json()["total"] == 4
    assert {item["id"] for item in by_name.json()["items"]} == {
        product["id"] for product in products
    }
    assert active.json()["items"] == [products[2]]
    assert active.json()["total"] == 1
    assert inactive.json() == {"items": [products[1]], "page": 2, "size": 1, "total": 3}

    inactive_only = client.get("/products", params={"active": "false", "size": 100})
    assert inactive_only.status_code == 200
    assert products[0]["id"] in {item["id"] for item in inactive_only.json()["items"]}
    assert all(item["active"] is False for item in inactive_only.json()["items"])


@pytest.mark.parametrize("symbol", ["%", "_"])
def test_product_name_filter_treats_wildcards_literally(
    database_client: TestClient, symbol: str
) -> None:
    client = database_client
    marker = uuid4().hex
    expected = client.post(
        "/products", json={"name": f"Tea {marker}{symbol}mint", "price": "5.00"}
    )
    other = client.post(
        "/products", json={"name": f"Tea {marker}Xmint", "price": "5.00"}
    )
    assert expected.status_code == other.status_code == 201

    response = client.get("/products", params={"name": f"{marker}{symbol}mint"})

    assert response.status_code == 200
    assert response.json() == {
        "items": [expected.json()],
        "page": 1,
        "size": 20,
        "total": 1,
    }


def test_order_pagination_counts_only_matching_orders(database_client: TestClient):
    client = database_client
    table_id = client.post(
        "/tables", json={"number": uuid4().int % 1_000_000 + 1, "capacity": 4}
    ).json()["id"]
    closed_ids = []
    for _ in range(2):
        created = client.post("/orders", json={"table_id": table_id, "items": []})
        assert created.status_code == 201
        order_id = created.json()["id"]
        assert client.post(f"/orders/{order_id}/close").status_code == 200
        closed_ids.append(order_id)
    assert (
        client.post("/orders", json={"table_id": table_id, "items": []}).status_code
        == 201
    )

    for page, order_id in enumerate(reversed(closed_ids), start=1):
        response = client.get(
            "/orders",
            params={"table_id": table_id, "status": "Fechado", "page": page, "size": 1},
        )
        assert response.status_code == 200
        data = response.json()
        assert (data["page"], data["size"], data["total"]) == (page, 1, 2)
        (order,) = data["items"]
        assert order["id"] == order_id
        assert order["status"] == "Fechado"
        assert "items" not in order

    past_end = client.get(
        "/orders",
        params={"table_id": table_id, "status": "Fechado", "page": 3, "size": 1},
    )
    assert past_end.status_code == 200
    assert past_end.json() == {"items": [], "page": 3, "size": 1, "total": 2}


@pytest.mark.parametrize("number", [0, -1])
def test_migrated_database_rejects_nonpositive_table_number(
    integration_session_factory: sessionmaker[Session], number: int
) -> None:
    with integration_session_factory() as session:
        session.add(Table(number=number, capacity=4))
        with pytest.raises(IntegrityError, match="check_table_number_gt_0"):
            session.commit()
        session.rollback()
        assert session.scalar(select(Table).where(Table.number == number)) is None


def test_concurrent_table_creation_returns_created_and_conflict(
    database_client: TestClient,
    integration_session_factory: sessionmaker[Session],
    monkeypatch,
) -> None:
    number = 300_000_000
    barrier = Barrier(2)
    original_lookup = TableRepository.get_by_number

    def synchronized_lookup(self, table_number, for_update=False):
        self.session.execute(text("SET LOCAL lock_timeout = '5s'"))
        table = original_lookup(self, table_number, for_update=for_update)
        assert table is None
        barrier.wait(timeout=5)
        return table

    payload = {"number": number, "capacity": 4}
    with monkeypatch.context() as concurrent_patch:
        concurrent_patch.setattr(TableRepository, "get_by_number", synchronized_lookup)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(database_client.post, "/tables", json=payload)
                for _ in range(2)
            ]
            responses = [future.result(timeout=10) for future in futures]

    assert sorted(response.status_code for response in responses) == [201, 409]
    conflict = next(response for response in responses if response.status_code == 409)
    assert conflict.json() == {
        "code": "table_number_already_exists",
        "detail": str(TableNumberAlreadyExists(number)),
    }
    with integration_session_factory() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(Table).where(Table.number == number)
            )
            == 1
        )

    assert database_client.post("/tables", json=payload).status_code == 409
    assert (
        database_client.post(
            "/tables", json={"number": number + 1, "capacity": 4}
        ).status_code
        == 201
    )
