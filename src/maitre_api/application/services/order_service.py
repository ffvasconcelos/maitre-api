from uuid import UUID

from maitre_api.application.ports.unit_of_work import UnitOfWork
from maitre_api.application.schemas.order import (
    OrderCreate,
    OrderItemCreate,
    OrderListQuery,
)
from maitre_api.application.schemas.pagination import Page
from maitre_api.domain.entities.order import Order
from maitre_api.domain.entities.order_item import OrderItem
from maitre_api.domain.exceptions.order import OrderNotFound
from maitre_api.domain.exceptions.product import ProductNotActive, ProductNotFound
from maitre_api.domain.exceptions.table import TableNotFound


class OrderService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def create_order(self, order_create: OrderCreate) -> Order:
        with self._uow as uow:
            table = uow.tables.get_by_id(order_create.table_id, for_update=True)

            if table is None:
                raise TableNotFound(order_create.table_id)
            table.occupy()
            uow.tables.save_status(table)

            order = uow.orders.add(
                Order(
                    table=table,
                    items=self._assemble_items(uow, order_create.items),
                )
            )
            uow.commit()
            return order

    def get_order_by_id(self, order_id: UUID) -> Order:
        with self._uow as uow:
            order = uow.orders.get_by_id(order_id)

            if order is None:
                raise OrderNotFound(order_id)

            return order

    def add_order_items(
        self, order_id: UUID, order_items: list[OrderItemCreate]
    ) -> Order:
        with self._uow as uow:
            order = uow.orders.get_by_id(order_id, for_update=True)

            if order is None:
                raise OrderNotFound(order_id)
            order.ensure_open()

            items = self._assemble_items(uow, order_items)
            order.add_items(items)
            updated_order = uow.orders.add_items(order, items)
            uow.commit()

            return updated_order

    def list_orders(self, query: OrderListQuery) -> Page[Order]:
        with self._uow as uow:
            return uow.orders.list(query)

    def close_order(self, order_id: UUID) -> Order:
        with self._uow as uow:
            order = uow.orders.get_by_id(order_id, for_update=True)

            if order is None:
                raise OrderNotFound(order_id)

            order.close()
            order.table.release()
            uow.orders.save_status(order)
            uow.tables.save_status(order.table)
            uow.commit()

            return order

    def cancel_order(self, order_id: UUID) -> Order:
        with self._uow as uow:
            order = uow.orders.get_by_id(order_id, for_update=True)

            if order is None:
                raise OrderNotFound(order_id)

            order.cancel()
            order.table.release()
            uow.orders.save_status(order)
            uow.tables.save_status(order.table)
            uow.commit()

            return order

    # Private functions
    def _assemble_items(
        self, uow: UnitOfWork, order_items: list[OrderItemCreate]
    ) -> list[OrderItem]:
        items = []

        for item in order_items:
            product = uow.products.get_by_id(item.product_id)

            if product is None:
                raise ProductNotFound(item.product_id)
            elif not product.active:
                raise ProductNotActive(item.product_id)

            items.append(
                OrderItem(
                    product=product, quantity=item.quantity, unit_price=product.price
                )
            )

        return items
