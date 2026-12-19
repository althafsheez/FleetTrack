"""Base schema classes and the paginated response envelope."""
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class APIModel(BaseModel):
    """Every request/response model. Field names follow the legacy column names (camelCase)
    so ORM rows validate directly and the JSON matches what the FleetTrack frontend expects."""
    model_config = ConfigDict(from_attributes=True, populate_by_name=True, str_strip_whitespace=True)


class Page(APIModel, Generic[T]):
    items: list[T]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)


class Message(APIModel):
    message: str
