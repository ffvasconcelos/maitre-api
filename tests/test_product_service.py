from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from maitre_api.application.schemas.pagination import Page
from maitre_api.application.schemas.product import ProductCreate, ProductListQuery
from maitre_api.application.services.product_service import ProductService
from maitre_api.domain.entities.product import Product
from maitre_api.domain.exceptions.product import ProductNotFound


def make_service() -> tuple[ProductService, MagicMock]:
    uow = MagicMock()
    uow.__enter__.return_value = uow
    return ProductService(uow), uow


def test_create_product_persists_and_commits() -> None:
    service, uow = make_service()
    product_data = ProductCreate(name="Soup", price=Decimal("8.50"))
    product = Product(name=product_data.name, price=product_data.price)
    uow.products.create.return_value = product

    result = service.create_product(product_data)

    assert result is product
    uow.products.create.assert_called_once_with(product_data)
    uow.commit.assert_called_once_with()


def test_get_product_returns_repository_result_without_committing() -> None:
    service, uow = make_service()
    product_id = uuid4()
    product = Product(name="Soup", price=Decimal("8.50"))
    uow.products.get_by_id.return_value = product

    result = service.get_product(product_id)

    assert result is product
    uow.products.get_by_id.assert_called_once_with(product_id)
    uow.commit.assert_not_called()


def test_list_products_returns_repository_results_without_committing() -> None:
    service, uow = make_service()
    products = [Product(name="Soup", price=Decimal("8.50"))]
    page = Page(products, page=2, size=1, total=3)
    query = ProductListQuery(name="Soup", active=False, page=2, size=1)
    uow.products.list.return_value = page

    assert service.list_products(query) is page
    uow.products.list.assert_called_once_with(query)
    uow.commit.assert_not_called()


def test_get_product_raises_when_product_does_not_exist() -> None:
    service, uow = make_service()
    product_id = uuid4()
    uow.products.get_by_id.return_value = None

    with pytest.raises(ProductNotFound):
        service.get_product(product_id)

    uow.products.get_by_id.assert_called_once_with(product_id)
    uow.commit.assert_not_called()
