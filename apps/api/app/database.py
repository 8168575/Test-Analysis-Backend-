from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import FastAPI, Request
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings


async def ensure_indexes(db: AsyncDatabase[Any]) -> None:
    await db.users.create_indexes(
        [IndexModel("clerk_id", unique=True), IndexModel("email", unique=True, sparse=True)]
    )
    await db.questions.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("status", ASCENDING)]),
            IndexModel([("topic", ASCENDING), ("difficulty", ASCENDING), ("type", ASCENDING)]),
        ]
    )
    await db.question_banks.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel("id", unique=True),
        ]
    )
    await db.passages.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel("id", unique=True),
        ]
    )
    await db.question_versions.create_index(
        [("question_id", ASCENDING), ("version", DESCENDING)], unique=True
    )
    await db.mocks.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("status", ASCENDING)]),
            IndexModel([("publication_status", ASCENDING), ("created_at", DESCENDING)]),
        ]
    )
    await db.mock_versions.create_index(
        [("mock_id", ASCENDING), ("version", DESCENDING)], unique=True
    )
    await db.attempts.create_indexes(
        [
            IndexModel([("user_id", ASCENDING), ("started_at", DESCENDING)]),
            IndexModel([("mock_id", ASCENDING), ("status", ASCENDING)]),
            IndexModel("id", unique=True),
        ]
    )
    await db.attempt_answers.create_indexes(
        [
            IndexModel([("attempt_id", ASCENDING), ("question_id", ASCENDING)], unique=True),
            IndexModel("idempotency_key", unique=True, sparse=True),
        ]
    )
    await db.attempt_events.create_index([("attempt_id", ASCENDING), ("occurred_at", ASCENDING)])
    await db.publication_reviews.create_index([("mock_id", ASCENDING), ("created_at", DESCENDING)])
    upload_indexes = await db.uploads.index_information()
    if "object_key_1" in upload_indexes:
        await db.uploads.drop_index("object_key_1")
    await db.uploads.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel("cloudinary_public_id", unique=True, sparse=True),
        ]
    )
    await db.jobs.create_indexes(
        [
            IndexModel([("status", ASCENDING), ("available_at", ASCENDING)]),
            IndexModel("lease_expires_at", sparse=True),
        ]
    )
    await db.mock_templates.create_indexes(
        [
            IndexModel([("owner_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel("id", unique=True),
        ]
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    client: AsyncMongoClient[Any] = AsyncMongoClient(settings.mongodb_uri)
    db = client[settings.mongodb_database]
    app.state.mongo_client = client
    app.state.db = db
    await db.command("ping")
    await ensure_indexes(db)
    from app.seed import seed_demo_data

    if settings.app_env == "development":
        await seed_demo_data(db)
    yield
    await client.close()


def get_database(request: Request) -> AsyncDatabase[Any]:
    return cast(AsyncDatabase[Any], request.app.state.db)
