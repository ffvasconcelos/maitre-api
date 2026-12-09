import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from maitre_api.application.schemas.pagination import Page
from maitre_api.application.schemas.product import ProductCreate, ProductListQuery
from maitre_api.domain.entities.product import Product
from maitre_api.infrastructure.database.models.product import Product as ProductModel
from maitre_api.infrastructure.repositories.mappers import to_product


class ProductRepository:
    def __init__(self, session: Session):
        self.session = session

    def get_by_id(self, product_id: uuid.UUID) -> Product | None:
        model = self.session.get(ProductModel, product_id)
        return to_product(model) if model is not None else None

    def create(self, product_data: ProductCreate) -> Product:
        new_product = ProductModel(
            name=product_data.name,
            description=product_data.description,
            price=product_data.price,
            active=product_data.active,
        )

        self.session.add(new_product)
        self.session.flush()
        return to_product(new_product)

    def list(self, query: ProductListQuery) -> Page[Product]:
        conditions = []
        if query.name:
            conditions.append(ProductModel.name.icontains(query.name, autoescape=True))
        if query.active is not None:
            conditions.append(ProductModel.active == query.active)

        total = self.session.execute(
            select(func.count()).select_from(ProductModel).where(*conditions)
        ).scalar_one()
        if query.offset >= total:
            return Page([], query.page, query.size, total)

        statement = (
            select(ProductModel)
            .where(*conditions)
            .order_by(ProductModel.created_at.desc(), ProductModel.id.desc())
            .offset(query.offset)
            .limit(query.size)
        )
        items = [to_product(model) for model in self.session.scalars(statement)]
        return Page(items, query.page, query.size, total)
