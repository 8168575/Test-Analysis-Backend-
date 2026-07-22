from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(db: Annotated[AsyncDatabase[Any], Depends(get_database)]) -> dict[str, str]:
    await db.command("ping")
    return {"status": "ready"}
