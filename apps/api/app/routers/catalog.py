from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.database import get_database

router = APIRouter(tags=["catalog"])


@router.get("/catalog")
async def catalog(
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    topic: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {"publication_status": "published", "visibility": "public"}
    if topic:
        query["topics"] = topic
    return (
        await db.mocks.find(query, {"_id": 0})
        .sort("created_at", DESCENDING)
        .limit(limit)
        .to_list(limit)
    )


@router.get("/catalog/{mock_id}")
async def catalog_detail(
    mock_id: str, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> dict[str, Any]:
    mock = await db.mocks.find_one(
        {"id": mock_id, "publication_status": "published", "visibility": "public"}, {"_id": 0}
    )
    if not mock:
        raise HTTPException(status_code=404, detail="Mock not found")
    version = await db.mock_versions.find_one(
        {"mock_id": mock_id, "version": mock["current_version"]},
        {"_id": 0, "question_version_ids": 0},
    )
    return {**mock, "version": version}
