from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.auth import UserDep
from app.database import get_database
from app.domain.models import QuestionVersion

router = APIRouter(tags=["content"])


class CreateQuestionRequest(BaseModel):
    bank_id: str | None = None
    question: QuestionVersion


class CreateBankRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)


class CreatePassageRequest(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    text: str = Field(min_length=20, max_length=50000)
    source_reference: str | None = Field(default=None, max_length=500)


class CreateTemplateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    filters: dict[str, Any] = Field(default_factory=dict)


class CreateMockRequest(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    description: str = Field(default="", max_length=2000)
    duration_minutes: int = Field(ge=1, le=360)
    question_version_ids: list[str] = Field(min_length=1, max_length=500)
    visibility: Literal["private", "public"] = "private"


class GenerateMockRequest(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    count: int = Field(ge=1, le=200)
    duration_minutes: int = Field(ge=1, le=360)
    topics: list[str] = Field(default_factory=list)
    difficulties: list[str] = Field(default_factory=list)
    types: list[str] = Field(default_factory=list)
    source: Literal["personal", "system", "mixed"] = "mixed"


@router.get("/banks")
async def list_banks(
    user: UserDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.question_banks.find({"owner_id": {"$in": [user.id, "system"]}}, {"_id": 0})
        .sort("created_at", DESCENDING)
        .to_list(100)
    )


@router.post("/banks", status_code=201)
async def create_bank(
    payload: CreateBankRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    bank = {
        "id": f"bank-{uuid4().hex}",
        "owner_id": user.id,
        "name": payload.name,
        "description": payload.description,
        "created_at": datetime.now(UTC),
    }
    await db.question_banks.insert_one(bank.copy())
    return bank


@router.get("/passages")
async def list_passages(
    user: UserDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.passages.find({"owner_id": {"$in": [user.id, "system"]}}, {"_id": 0})
        .sort("created_at", DESCENDING)
        .to_list(100)
    )


@router.post("/passages", status_code=201)
async def create_passage(
    payload: CreatePassageRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    passage = {
        "id": f"passage-{uuid4().hex}",
        "owner_id": user.id,
        **payload.model_dump(),
        "created_at": datetime.now(UTC),
    }
    await db.passages.insert_one(passage.copy())
    return passage


@router.get("/templates")
async def list_templates(
    user: UserDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.mock_templates.find({"owner_id": {"$in": [user.id, "system"]}}, {"_id": 0})
        .sort("created_at", DESCENDING)
        .to_list(100)
    )


@router.post("/templates", status_code=201)
async def create_template(
    payload: CreateTemplateRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    template = {
        "id": f"template-{uuid4().hex}",
        "owner_id": user.id,
        **payload.model_dump(),
        "created_at": datetime.now(UTC),
    }
    await db.mock_templates.insert_one(template.copy())
    return template


@router.get("/questions")
async def list_questions(
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[dict[str, Any]]:
    headers = (
        await db.questions.find(
            {"$or": [{"owner_id": user.id}, {"owner_id": "system"}]}, {"_id": 0}
        )
        .sort("created_at", DESCENDING)
        .limit(limit)
        .to_list(limit)
    )
    if not headers:
        return []
    keys = [(item["id"], item["current_version"]) for item in headers]
    versions = await db.question_versions.find(
        {"$or": [{"question_id": qid, "version": version} for qid, version in keys]}, {"_id": 0}
    ).to_list(None)
    owners = {item["id"]: item["owner_id"] for item in headers}
    return [{**item, "owner_id": owners[item["question_id"]]} for item in versions]


@router.post("/questions", status_code=201)
async def create_question(
    payload: CreateQuestionRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    if payload.bank_id:
        bank = await db.question_banks.find_one(
            {"id": payload.bank_id, "owner_id": {"$in": [user.id, "system"]}}
        )
        if not bank:
            raise HTTPException(status_code=422, detail="Question bank is unavailable")
    if payload.question.passage_id:
        passage = await db.passages.find_one(
            {"id": payload.question.passage_id, "owner_id": {"$in": [user.id, "system"]}}
        )
        if not passage:
            raise HTTPException(status_code=422, detail="Passage is unavailable")
    now = datetime.now(UTC)
    question_id = f"q-{uuid4().hex}"
    version_data = payload.question.model_copy(
        update={"id": f"{question_id}-v1", "question_id": question_id, "version": 1}
    ).model_dump(mode="json")
    await db.question_versions.insert_one(version_data.copy())
    await db.questions.insert_one(
        {
            "id": question_id,
            "bank_id": payload.bank_id,
            "owner_id": user.id,
            "current_version": 1,
            "type": payload.question.type,
            "topic": payload.question.topic,
            "difficulty": payload.question.difficulty,
            "status": "draft",
            "created_at": now,
            "updated_at": now,
        }
    )
    return version_data


@router.get("/mocks")
async def list_mocks(
    user: UserDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.mocks.find(
            {"$or": [{"owner_id": user.id}, {"publication_status": "published"}]}, {"_id": 0}
        )
        .sort("updated_at", DESCENDING)
        .limit(100)
        .to_list(100)
    )


async def _create_mock(
    payload: CreateMockRequest, user_id: str, db: AsyncDatabase[Any]
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(payload.question_version_ids))
    available = await db.question_versions.count_documents({"id": {"$in": unique_ids}})
    if available != len(unique_ids):
        raise HTTPException(status_code=422, detail="One or more question versions do not exist")
    mock_id = f"mock-{uuid4().hex}"
    now = datetime.now(UTC)
    mock = {
        "id": mock_id,
        "owner_id": user_id,
        "title": payload.title,
        "description": payload.description,
        "current_version": 1,
        "publication_status": "draft",
        "visibility": payload.visibility,
        "created_at": now,
        "updated_at": now,
    }
    await db.mocks.insert_one(mock.copy())
    await db.mock_versions.insert_one(
        {
            "id": f"{mock_id}-v1",
            "mock_id": mock_id,
            "version": 1,
            "title": payload.title,
            "description": payload.description,
            "duration_minutes": payload.duration_minutes,
            "question_version_ids": unique_ids,
            "created_at": now,
        }
    )
    return mock


@router.post("/mocks", status_code=201)
async def create_mock(
    payload: CreateMockRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    return await _create_mock(payload, user.id, db)


@router.post("/mocks/generate", status_code=201)
async def generate_mock(
    payload: GenerateMockRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    owner_query: dict[str, Any]
    if payload.source == "personal":
        owner_query = {"owner_id": user.id}
    elif payload.source == "system":
        owner_query = {"owner_id": "system"}
    else:
        owner_query = {"owner_id": {"$in": [user.id, "system"]}}
    query: dict[str, Any] = owner_query
    if payload.topics:
        query["topic"] = {"$in": payload.topics}
    if payload.difficulties:
        query["difficulty"] = {"$in": payload.difficulties}
    if payload.types:
        query["type"] = {"$in": payload.types}
    cursor = await db.questions.aggregate([{"$match": query}, {"$sample": {"size": payload.count}}])
    headers = await cursor.to_list(payload.count)
    if len(headers) < payload.count:
        raise HTTPException(
            status_code=422, detail=f"Only {len(headers)} matching questions are available"
        )
    version_pairs = [{"question_id": q["id"], "version": q["current_version"]} for q in headers]
    versions = await db.question_versions.find({"$or": version_pairs}, {"_id": 0, "id": 1}).to_list(
        None
    )
    return await _create_mock(
        CreateMockRequest(
            title=payload.title,
            duration_minutes=payload.duration_minutes,
            question_version_ids=[q["id"] for q in versions],
        ),
        user.id,
        db,
    )


@router.post("/publications/{mock_id}/submit")
async def submit_publication(
    mock_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, str]:
    result = await db.mocks.update_one(
        {"id": mock_id, "owner_id": user.id, "publication_status": {"$in": ["draft", "rejected"]}},
        {"$set": {"publication_status": "submitted", "submitted_at": datetime.now(UTC)}},
    )
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="Mock cannot be submitted in its current state")
    return {"status": "submitted"}


@router.post("/reports")
async def create_report(
    payload: dict[str, Any],
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, str]:
    target_id = str(payload.get("target_id", ""))
    reason = str(payload.get("reason", ""))
    if not target_id or len(reason) < 5:
        raise HTTPException(status_code=422, detail="Target and a meaningful reason are required")
    report_id = f"report-{uuid4().hex}"
    await db.reports.insert_one(
        {
            "id": report_id,
            "reporter_id": user.id,
            "target_id": target_id,
            "reason": reason,
            "status": "open",
            "created_at": datetime.now(UTC),
        }
    )
    return {"id": report_id, "status": "open"}
