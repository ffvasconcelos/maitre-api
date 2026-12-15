from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from maitre_api.application.schemas.order import (
    OrderCreate,
    OrderItemCreate,
    OrderListQuery,
    OrderListResponse,
    OrderResponse,
)
from maitre_api.application.schemas.pagination import Page, PageResponse
from maitre_api.domain.entities.order import Order
from maitre_api.presentation.http.auth import checkout
from maitre_api.presentation.http.dependencies import OrderServiceDep
from maitre_api.presentation.http.schemas.error import error_responses

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(404, 409),
)
def create_order(order: OrderCreate, service: OrderServiceDep) -> Order:
    return service.create_order(order)


@router.post(
    "/{order_id}/items",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(404, 409),
)
def add_order_items(
    order_id: UUID, order_items: list[OrderItemCreate], service: OrderServiceDep
) -> Order:
    return service.add_order_items(order_id, order_items)


@router.post(
    "/{order_id}/close",
    dependencies=[checkout],
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    responses=error_responses(404, 409),
)
def close_order(order_id: UUID, service: OrderServiceDep) -> Order:
    return service.close_order(order_id)


@router.post(
    "/{order_id}/cancel",
    dependencies=[checkout],
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    responses=error_responses(404, 409),
)
def cancel_order(order_id: UUID, service: OrderServiceDep) -> Order:
    return service.cancel_order(order_id)


@router.get(
    "", response_model=PageResponse[OrderListResponse], status_code=status.HTTP_200_OK
)
def list_orders(
    query: Annotated[OrderListQuery, Query()], service: OrderServiceDep
) -> Page[Order]:
    return service.list_orders(query)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    responses=error_responses(404),
)
def get_order_by_id(order_id: UUID, service: OrderServiceDep) -> Order:
    return service.get_order_by_id(order_id)
