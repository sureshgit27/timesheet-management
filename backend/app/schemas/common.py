from typing import Generic, TypeVar, Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from decimal import Decimal

T = TypeVar("T")
Name150 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
Name200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Rate = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class OutputModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
