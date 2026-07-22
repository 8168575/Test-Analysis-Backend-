from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.auth import CurrentUser, require_roles
from app.database import get_database

router = APIRouter(prefix="/admin", tags=["admin"])
ReviewerDep = Annotated[CurrentUser, Depends(require_roles("reviewer", "admin"))]
AdminDep = Annotated[CurrentUser, Depends(require_roles("admin"))]


class PublicationDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str = Field(default="", max_length=4000)


class ManualGrade(BaseModel):
    awarded: float = Field(ge=0, le=3)
    feedback: str = Field(min_length=1, max_length=2000)


@router.get("/publications")
async def pending_publications(
    _: ReviewerDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> list[dict[str, Any]]:
    return (
        await db.mocks.find({"publication_status": "submitted"}, {"_id": 0})
        .sort("submitted_at", DESCENDING)
        .to_list(100)
    )


@router.post("/publications/{mock_id}")
async def review_publication(
    mock_id: str,
    payload: PublicationDecision,
    reviewer: ReviewerDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, str]:
    now = datetime.now(UTC)
    result = await db.mocks.update_one(
        {"id": mock_id, "publication_status": "submitted"},
        {
            "$set": {
                "publication_status": payload.decision,
                "visibility": "public" if payload.decision == "approved" else "private",
                "reviewed_at": now,
            }
        },
    )
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="Publication is not awaiting review")
    await db.publication_reviews.insert_one(
        {
            "mock_id": mock_id,
            "reviewer_id": reviewer.id,
            "decision": payload.decision,
            "notes": payload.notes,
            "created_at": now,
        }
    )
    if payload.decision == "approved":
        await db.mocks.update_one({"id": mock_id}, {"$set": {"publication_status": "published"}})
    return {"status": "published" if payload.decision == "approved" else "rejected"}


@router.get("/grades")
async def pending_grades(
    _: ReviewerDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.subjective_grades.find({"status": {"$in": ["failed", "needs_review"]}}, {"_id": 0})
        .limit(100)
        .to_list(100)
    )


@router.post("/grades/{attempt_id}/{question_id}")
async def manual_grade(
    attempt_id: str,
    question_id: str,
    payload: ManualGrade,
    reviewer: ReviewerDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    grade = {
        "awarded": payload.awarded,
        "feedback": payload.feedback,
        "confidence": 1,
        "status": "final",
        "reviewer_id": reviewer.id,
        "graded_at": datetime.now(UTC),
    }
    await db.subjective_grades.update_one(
        {"attempt_id": attempt_id, "question_id": question_id}, {"$set": grade}, upsert=True
    )
    from app.worker import finalize_attempt_score

    await finalize_attempt_score(db, attempt_id)
    return grade


@router.get("/users")
async def list_users(
    _: AdminDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.users.find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(200).to_list(200)
    )


@router.get("/reports")
async def list_reports(
    _: ReviewerDep, db: Annotated[AsyncDatabase[Any], Depends(get_database)]
) -> list[dict[str, Any]]:
    return (
        await db.reports.find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(200).to_list(200)
    )
