from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """The process is running."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    """Both databases answer. Otherwise the error is 503."""
    for pool in request.app.state.pools.values():
        async with pool.connect() as connection:
            await connection.execute(text("SELECT 1"))
    return {"status": "ok"}
