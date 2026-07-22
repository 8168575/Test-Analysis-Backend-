"""Create the initial MongoDB collections and validation rules."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from pymongo import AsyncMongoClient
from pymongo.errors import CollectionInvalid

from app.config import get_settings

COLLECTIONS = (
    "users",
    "question_banks",
    "passages",
    "questions",
    "question_versions",
    "mocks",
    "mock_versions",
    "publication_reviews",
    "reports",
    "attempts",
    "attempt_answers",
    "attempt_events",
    "subjective_grades",
    "uploads",
    "jobs",
    "mock_templates",
    "aggregate_stats",
    "usage_counters",
)

BASE_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "properties": {"id": {"bsonType": "string"}},
    }
}


async def migrate() -> None:
    settings = get_settings()
    client: AsyncMongoClient = AsyncMongoClient(settings.mongodb_uri)
    database = client[settings.mongodb_database]
    try:
        for collection in COLLECTIONS:
            try:
                await database.create_collection(collection, validator=BASE_VALIDATOR)
            except CollectionInvalid:
                await database.command("collMod", collection, validator=BASE_VALIDATOR)
        await database.schema_migrations.update_one(
            {"id": "001_initial"},
            {"$setOnInsert": {"id": "001_initial", "applied_at": datetime.now(UTC)}},
            upsert=True,
        )
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(migrate())
