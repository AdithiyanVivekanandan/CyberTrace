"""Reads rows into Pydantic models."""

from collections.abc import Mapping

from pydantic import BaseModel
from sqlalchemy import TextClause
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.paging import Page, PageRequest


async def read_one[Model: BaseModel](
    connection: AsyncConnection, query: TextClause, values: Mapping[str, object], model: type[Model]
) -> Model | None:
    row = (await connection.execute(query, values)).mappings().first()
    return model.model_validate(dict(row)) if row else None


async def read_page[Model: BaseModel](
    connection: AsyncConnection,
    query: TextClause,
    values: Mapping[str, object],
    page: PageRequest,
    model: type[Model],
) -> Page[Model]:
    """Run a query that ends with LIMIT :limit OFFSET :offset. One extra row shows there is more."""
    paging = {"limit": page.limit + 1, "offset": page.offset}
    rows = (await connection.execute(query, {**values, **paging})).mappings().all()
    items = [model.model_validate(dict(row)) for row in rows[: page.limit]]
    more = len(rows) > page.limit
    return Page[Model](items=items, next_offset=page.offset + page.limit if more else None)
