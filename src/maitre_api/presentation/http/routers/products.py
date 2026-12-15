from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from maitre_api.application.schemas.pagination import Page, PageResponse
from maitre_api.application.schemas.product import (
    ProductCreate,
    ProductListQuery,
    ProductResponse,
)
from maitre_api.domain.entities.product import Product
from maitre_api.presentation.http.auth import admin
from maitre_api.presentation.http.dependencies import ProductServiceDep
from maitre_api.presentation.http.schemas.error import error_responses

router = APIRouter(prefix="/products", tags=["Products"])


@router.post(
    "",
    dependencies=[admin],
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product(product: ProductCreate, service: ProductServiceDep) -> Product:
    return service.create_product(product)


@router.get(
    "", response_model=PageResponse[ProductResponse], status_code=status.HTTP_200_OK
)
def list_products(
    query: Annotated[ProductListQuery, Query()], service: ProductServiceDep
) -> Page[Product]:
    return service.list_products(query)


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
    status_code=status.HTTP_200_OK,
    responses=error_responses(404),
)
def get_product_by_id(product_id: UUID, service: ProductServiceDep) -> Product:
    return service.get_product(product_id)
