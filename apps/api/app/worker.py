from __future__ import annotations

import asyncio
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3  # type: ignore[import-untyped]
from pymongo import AsyncMongoClient, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings, get_settings
from app.services.extraction import extract_text, parse_questions
from app.services.grading import grade_subjective


async def _download_upload(
    upload: dict[str, Any], settings: Settings
) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    if upload.get("local_path"):
        return Path(upload["local_path"]), None
    if not settings.r2_account_id:
        raise RuntimeError("R2 is not configured and no local upload exists")
    temporary = tempfile.TemporaryDirectory(prefix="mockready-")
    path = Path(temporary.name) / Path(upload["object_key"]).name
    client = boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
    )
    await asyncio.to_thread(
        client.download_file, settings.r2_bucket, upload["object_key"], str(path)
    )
    return path, temporary


async def process_extraction(
    db: AsyncDatabase[Any], job: dict[str, Any], settings: Settings
) -> None:
    upload = await db.uploads.find_one({"id": job["upload_id"]}, {"_id": 0})
    if not upload:
        raise RuntimeError("Upload record was removed")
    await db.uploads.update_one(
        {"id": upload["id"]}, {"$set": {"status": "processing", "progress_pct": 10}}
    )
    path, temporary = await _download_upload(upload, settings)
    try:
        raw_text, pages = await asyncio.to_thread(
            extract_text, path, upload["content_type"], settings.max_pdf_pages
        )
        await db.uploads.update_one({"id": upload["id"]}, {"$set": {"progress_pct": 75}})
        questions = parse_questions(raw_text)
        await db.uploads.update_one(
            {"id": upload["id"]},
            {
                "$set": {
                    "status": "ready",
                    "progress_pct": 100,
                    "raw_text": raw_text,
                    "pages": pages,
                    "extracted_questions": questions,
                    "completed_at": datetime.now(UTC),
                }
            },
        )
    finally:
        if temporary:
            temporary.cleanup()


async def finalize_attempt_score(db: AsyncDatabase[Any], attempt_id: str) -> None:
    attempt = await db.attempts.find_one({"id": attempt_id}, {"_id": 0})
    if not attempt or not attempt.get("result"):
        return
    subjective_ids = [q["question_id"] for q in attempt["questions"] if q["type"] == "subjective"]
    grades = await db.subjective_grades.find(
        {
            "attempt_id": attempt_id,
            "question_id": {"$in": subjective_ids},
            "status": {"$in": ["provisional", "final"]},
        },
        {"_id": 0},
    ).to_list(None)
    grade_map = {grade["question_id"]: grade for grade in grades}
    pending = len(subjective_ids) - len(grades)
    lines = attempt["result"]["lines"]
    for line in lines:
        grade = grade_map.get(line["question_id"])
        if grade:
            line["awarded"] = max(0, min(3, float(grade["awarded"])))
            line["state"] = "correct" if line["awarded"] == 3 else "partial"
    result = {
        **attempt["result"],
        "lines": lines,
        "score": sum(float(line["awarded"]) for line in lines),
        "pending_subjective": pending,
        "provisional": pending > 0 or any(grade.get("status") != "final" for grade in grades),
    }
    await db.attempts.update_one(
        {"id": attempt_id},
        {"$set": {"result": result, "status": "completed" if pending == 0 else "grading"}},
    )


async def process_grade(db: AsyncDatabase[Any], job: dict[str, Any], settings: Settings) -> None:
    attempt = await db.attempts.find_one({"id": job["attempt_id"]}, {"_id": 0})
    answer = await db.attempt_answers.find_one(
        {"attempt_id": job["attempt_id"], "question_id": job["question_id"]}, {"_id": 0}
    )
    if not attempt or not answer:
        raise RuntimeError("Attempt answer is unavailable")
    question = next(
        (q for q in attempt["questions"] if q["question_id"] == job["question_id"]), None
    )
    if not question:
        raise RuntimeError("Question snapshot is unavailable")
    response = answer["answer"].get("subjective_text", "")
    grade = await asyncio.to_thread(
        grade_subjective,
        question["text"],
        question.get("rubric", ""),
        question.get("model_answer", ""),
        response,
        settings,
    )
    status = "needs_review" if grade.confidence < 0.55 else "provisional"
    await db.subjective_grades.update_one(
        {"attempt_id": job["attempt_id"], "question_id": job["question_id"]},
        {
            "$set": {
                **grade.model_dump(),
                "attempt_id": job["attempt_id"],
                "question_id": job["question_id"],
                "status": status,
                "graded_at": datetime.now(UTC),
            }
        },
        upsert=True,
    )
    if status == "provisional":
        await finalize_attempt_score(db, job["attempt_id"])


async def claim_job(db: AsyncDatabase[Any]) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    return await db.jobs.find_one_and_update(
        {
            "$or": [
                {"status": "queued", "available_at": {"$lte": now}},
                {"status": "processing", "lease_expires_at": {"$lte": now}},
            ]
        },
        {
            "$set": {
                "status": "processing",
                "lease_expires_at": now + timedelta(minutes=15),
                "started_at": now,
            },
            "$inc": {"attempts": 1},
        },
        sort=[("available_at", 1)],
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )


async def run_worker() -> None:
    settings = get_settings()
    client: AsyncMongoClient[Any] = AsyncMongoClient(settings.mongodb_uri)
    db = client[settings.mongodb_database]
    await db.command("ping")
    try:
        while True:
            job = await claim_job(db)
            if not job:
                await asyncio.sleep(2)
                continue
            try:
                if job["type"] == "extract_upload":
                    await process_extraction(db, job, settings)
                elif job["type"] == "grade_subjective":
                    await process_grade(db, job, settings)
                else:
                    raise RuntimeError(f"Unknown job type: {job['type']}")
                await db.jobs.update_one(
                    {"id": job["id"]},
                    {
                        "$set": {"status": "completed", "completed_at": datetime.now(UTC)},
                        "$unset": {"lease_expires_at": ""},
                    },
                )
            except Exception as exc:
                attempts = int(job.get("attempts", 1))
                terminal = attempts >= 3
                await db.jobs.update_one(
                    {"id": job["id"]},
                    {
                        "$set": {
                            "status": "failed" if terminal else "queued",
                            "error": str(exc)[:2000],
                            "available_at": datetime.now(UTC) + timedelta(minutes=attempts * 2),
                        },
                        "$unset": {"lease_expires_at": ""},
                    },
                )
                if job["type"] == "extract_upload":
                    await db.uploads.update_one(
                        {"id": job["upload_id"]},
                        {
                            "$set": {
                                "status": "failed" if terminal else "queued",
                                "error": str(exc)[:2000],
                            }
                        },
                    )
                elif terminal:
                    await db.subjective_grades.update_one(
                        {"attempt_id": job["attempt_id"], "question_id": job["question_id"]},
                        {"$set": {"status": "failed", "error": str(exc)[:2000]}},
                        upsert=True,
                    )
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(run_worker())
