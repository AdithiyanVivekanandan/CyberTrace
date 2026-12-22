"""Every list has a maximum size."""

from typing import Annotated

from pydantic import BaseModel, Field


class PageRequest(BaseModel):
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0


class Page[Item](BaseModel):
    items: list[Item]
    next_offset: int | None = Field(description="Send it as offset for the next page")
