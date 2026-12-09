from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field


class Pagination(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number, starting at 1.")
    size: int = Field(default=20, ge=1, le=100, description="Maximum items per page.")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    page: int
    size: int
    total: int


class PageResponse[T](BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[T]
    page: int
    size: int
    total: int = Field(description="Number of matching records across all pages.")
