from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.auth import UserDep
from app.database import get_database
from app.domain.models import AnswerValue, AttemptStatus, QuestionSnapshot, QuestionType
from app.domain.scoring import score_objective

router = APIRouter(prefix="/attempts", tags=["attempts"])


class StartAttemptRequest(BaseModel):
    mock_id: str
    offline: bool = False


class SaveAnswerRequest(BaseModel):
    question_id: str
    answer: AnswerValue = Field(default_factory=AnswerValue)
    marked_for_review: bool = False
    time_delta_ms: int = Field(default=0, ge=0, le=3_600_000)
    revision: int = Field(ge=0)


class AttemptEventRequest(BaseModel):
    question_id: str
    event: Literal["enter", "leave"]
    client_at: datetime | None = None


def _student_question(question: dict[str, Any]) -> dict[str, Any]:
    blocked = {
        "correct_option_ids",
        "numerical_answer",
        "numerical_min",
        "numerical_max",
        "rubric",
        "model_answer",
        "explanation",
    }
    return {key: value for key, value in question.items() if key not in blocked}


async def _load_attempt(db: AsyncDatabase[Any], attempt_id: str, user_id: str) -> dict[str, Any]:
    attempt = await db.attempts.find_one({"id": attempt_id, "user_id": user_id}, {"_id": 0})
    if not attempt:
        raise HTTPException(status_code=404, detail="Attempt not found")
    return cast(dict[str, Any], attempt)


@router.post("/start", status_code=201)
async def start_attempt(
    payload: StartAttemptRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    mock = await db.mocks.find_one({"id": payload.mock_id}, {"_id": 0})
    if not mock or (mock["owner_id"] != user.id and mock.get("publication_status") != "published"):
        raise HTTPException(status_code=404, detail="Mock not found")
    if payload.offline and mock.get("visibility") == "public":
        raise HTTPException(status_code=422, detail="Public mocks cannot be attempted offline")
    version = await db.mock_versions.find_one(
        {"mock_id": payload.mock_id, "version": mock["current_version"]}, {"_id": 0}
    )
    if not version:
        raise HTTPException(status_code=409, detail="Mock has no active version")
    questions = await db.question_versions.find(
        {"id": {"$in": version["question_version_ids"]}}, {"_id": 0}
    ).to_list(None)
    question_by_id = {q["id"]: q for q in questions}
    ordered = [
        question_by_id[qid] for qid in version["question_version_ids"] if qid in question_by_id
    ]
    if len(ordered) != len(version["question_version_ids"]):
        raise HTTPException(status_code=409, detail="Mock references unavailable questions")
    passage_ids = {question.get("passage_id") for question in ordered if question.get("passage_id")}
    if passage_ids:
        passages = await db.passages.find(
            {"id": {"$in": list(passage_ids)}}, {"_id": 0, "id": 1, "text": 1}
        ).to_list(None)
        passage_text = {passage["id"]: passage["text"] for passage in passages}
        ordered = [
            {**question, "passage_text": passage_text.get(question.get("passage_id"))}
            for question in ordered
        ]
    now = datetime.now(UTC)
    attempt_id = f"attempt-{uuid4().hex}"
    attempt = {
        "id": attempt_id,
        "user_id": user.id,
        "mock_id": mock["id"],
        "mock_version": version["version"],
        "title": version["title"],
        "questions": ordered,
        "sections": version.get("sections", []),
        "started_at": now,
        "deadline_at": now + timedelta(minutes=version["duration_minutes"]),
        "submitted_at": None,
        "status": AttemptStatus.ACTIVE,
        "revision": 0,
        "is_offline": payload.offline,
        "is_verified": not payload.offline,
    }
    await db.attempts.insert_one(attempt.copy())
    return {**attempt, "questions": [_student_question(q) for q in ordered]}


@router.get("/{attempt_id}")
async def active_attempt(
    attempt_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    attempt = await _load_attempt(db, attempt_id, user.id)
    answers = await db.attempt_answers.find({"attempt_id": attempt_id}, {"_id": 0}).to_list(None)
    result = {**attempt, "answers": answers}
    if attempt["status"] == AttemptStatus.ACTIVE:
        result["questions"] = [_student_question(q) for q in attempt["questions"]]
    return result


@router.put("/{attempt_id}/answers")
async def save_answer(
    attempt_id: str,
    payload: SaveAnswerRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    if idempotency_key:
        prior = await db.attempt_answers.find_one({"idempotency_key": idempotency_key}, {"_id": 0})
        if prior:
            return {"revision": prior["attempt_revision"], "deduplicated": True}
    now = datetime.now(UTC)
    attempt = await db.attempts.find_one_and_update(
        {
            "id": attempt_id,
            "user_id": user.id,
            "status": AttemptStatus.ACTIVE,
            "revision": payload.revision,
            "$or": [{"is_offline": True}, {"deadline_at": {"$gt": now}}],
        },
        {"$inc": {"revision": 1}},
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    if not attempt:
        current = await _load_attempt(db, attempt_id, user.id)
        if current["status"] != AttemptStatus.ACTIVE:
            raise HTTPException(status_code=409, detail="Attempt is no longer active")
        if not current.get("is_offline") and current["deadline_at"] <= now:
            raise HTTPException(status_code=409, detail="Attempt time has expired")
        raise HTTPException(
            status_code=409,
            detail={"message": "Revision conflict", "revision": current["revision"]},
        )
    question_ids = {q["question_id"] for q in attempt["questions"]}
    if payload.question_id not in question_ids:
        raise HTTPException(status_code=422, detail="Question is not part of this attempt")
    answer_doc = {
        "attempt_id": attempt_id,
        "question_id": payload.question_id,
        "answer": payload.answer.model_dump(mode="json"),
        "marked_for_review": payload.marked_for_review,
        "time_spent_ms": payload.time_delta_ms,
        "saved_at": now,
        "attempt_revision": attempt["revision"],
        "idempotency_key": idempotency_key,
    }
    await db.attempt_answers.update_one(
        {"attempt_id": attempt_id, "question_id": payload.question_id},
        {
            "$set": {key: value for key, value in answer_doc.items() if key != "time_spent_ms"},
            "$inc": {"time_spent_ms": payload.time_delta_ms},
        },
        upsert=True,
    )
    return {"revision": attempt["revision"], "deduplicated": False}


@router.post("/{attempt_id}/events", status_code=202)
async def record_event(
    attempt_id: str,
    payload: AttemptEventRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, str]:
    await _load_attempt(db, attempt_id, user.id)
    await db.attempt_events.insert_one(
        {
            "attempt_id": attempt_id,
            "question_id": payload.question_id,
            "event": payload.event,
            "client_at": payload.client_at,
            "occurred_at": datetime.now(UTC),
        }
    )
    return {"status": "accepted"}


@router.post("/{attempt_id}/submit")
async def submit_attempt(
    attempt_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    attempt = await _load_attempt(db, attempt_id, user.id)
    if attempt["status"] != AttemptStatus.ACTIVE:
        if attempt.get("result"):
            return cast(dict[str, Any], attempt["result"])
        raise HTTPException(status_code=409, detail="Attempt is not active")
    answers = await db.attempt_answers.find({"attempt_id": attempt_id}, {"_id": 0}).to_list(None)
    answer_map = {
        item["question_id"]: AnswerValue.model_validate(item["answer"]) for item in answers
    }
    lines = [
        score_objective(QuestionSnapshot.model_validate(q), answer_map.get(q["question_id"]))
        for q in attempt["questions"]
    ]
    pending = sum(line.state == "pending" for line in lines)
    objective_score = sum(line.awarded for line in lines)
    maximum_score = sum(line.maximum for line in lines)
    answered = sum(line.state != "unanswered" for line in lines)
    correct = sum(line.state == "correct" for line in lines)
    incorrect = sum(line.state == "incorrect" for line in lines)
    negative_marks = sum(line.negative_marks for line in lines)
    result = {
        "attempt_id": attempt_id,
        "score": objective_score,
        "maximum_score": maximum_score,
        "accuracy": round((correct / answered * 100) if answered else 0, 2),
        "correct": correct,
        "incorrect": incorrect,
        "skipped": len(lines) - answered,
        "negative_marks": negative_marks,
        "pending_subjective": pending,
        "provisional": pending > 0,
        "lines": [line.model_dump(mode="json") for line in lines],
    }
    now = datetime.now(UTC)
    updated = await db.attempts.update_one(
        {"id": attempt_id, "status": AttemptStatus.ACTIVE},
        {
            "$set": {
                "status": AttemptStatus.GRADING if pending else AttemptStatus.COMPLETED,
                "submitted_at": now,
                "result": result,
            }
        },
    )
    if not updated.modified_count:
        latest = await _load_attempt(db, attempt_id, user.id)
        return cast(dict[str, Any], latest.get("result", result))
    for q in attempt["questions"]:
        if q["type"] == QuestionType.SUBJECTIVE and q["question_id"] in answer_map:
            await db.jobs.insert_one(
                {
                    "id": f"job-{uuid4().hex}",
                    "type": "grade_subjective",
                    "status": "queued",
                    "attempt_id": attempt_id,
                    "question_id": q["question_id"],
                    "available_at": now,
                    "attempts": 0,
                    "created_at": now,
                }
            )
    return result


@router.get("/{attempt_id}/review")
async def review_attempt(
    attempt_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    attempt = await _load_attempt(db, attempt_id, user.id)
    if attempt["status"] == AttemptStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="Submit the attempt before reviewing answers")
    answers = await db.attempt_answers.find({"attempt_id": attempt_id}, {"_id": 0}).to_list(None)
    grades = await db.subjective_grades.find({"attempt_id": attempt_id}, {"_id": 0}).to_list(None)
    return {**attempt, "answers": answers, "subjective_grades": grades}
