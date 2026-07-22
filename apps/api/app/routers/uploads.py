from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, cast
from uuid import uuid4

import boto3  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from pymongo.asynchronous.database import AsyncDatabase

from app.auth import UserDep
from app.config import Settings, get_settings
from app.database import get_database

router = APIRouter(prefix="/uploads", tags=["uploads"])
ALLOWED_TYPES = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}


class PresignRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str
    size: int = Field(gt=0)


@router.post("/presign", status_code=201)
async def presign_upload(
    payload: PresignRequest,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if payload.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Only PDF, PNG and JPEG uploads are accepted")
    if payload.size > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Upload exceeds the configured size limit")
    upload_id = f"upload-{uuid4().hex}"
    object_key = f"quarantine/{user.id}/{upload_id}{ALLOWED_TYPES[payload.content_type]}"
    now = datetime.now(UTC)
    await db.uploads.insert_one(
        {
            "id": upload_id,
            "owner_id": user.id,
            "filename": payload.filename,
            "content_type": payload.content_type,
            "size": payload.size,
            "object_key": object_key,
            "status": "awaiting_upload",
            "created_at": now,
        }
    )
    if settings.r2_account_id and settings.r2_access_key_id and settings.r2_secret_access_key:
        client = boto3.client(
            "s3",
            endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
        )
        url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.r2_bucket,
                "Key": object_key,
                "ContentType": payload.content_type,
            },
            ExpiresIn=600,
        )
        return {
            "id": upload_id,
            "upload_url": url,
            "method": "PUT",
            "headers": {"Content-Type": payload.content_type},
        }
    return {
        "id": upload_id,
        "upload_url": f"/uploads/local/{upload_id}",
        "method": "POST",
        "headers": {},
    }


@router.post("/local/{upload_id}")
async def local_upload(
    upload_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File()],
) -> dict[str, str]:
    upload = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
    if not upload or upload["status"] != "awaiting_upload":
        raise HTTPException(status_code=404, detail="Pending upload not found")
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes or len(data) != upload["size"]:
        raise HTTPException(status_code=422, detail="Uploaded size does not match the reservation")
    directory = Path("uploads") / user.id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{upload_id}{ALLOWED_TYPES[upload['content_type']]}"
    path.write_bytes(data)
    await db.uploads.update_one(
        {"id": upload_id}, {"$set": {"local_path": str(path), "status": "uploaded"}}
    )
    return {"status": "uploaded"}


@router.post("/{upload_id}/complete", status_code=202)
async def complete_upload(
    upload_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, str]:
    upload = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    if upload["status"] not in {"awaiting_upload", "uploaded"}:
        return {"id": upload_id, "status": upload["status"]}
    now = datetime.now(UTC)
    await db.uploads.update_one({"id": upload_id}, {"$set": {"status": "queued", "queued_at": now}})
    await db.jobs.insert_one(
        {
            "id": f"job-{uuid4().hex}",
            "type": "extract_upload",
            "upload_id": upload_id,
            "status": "queued",
            "available_at": now,
            "attempts": 0,
            "created_at": now,
        }
    )
    return {"id": upload_id, "status": "queued"}


@router.get("/{upload_id}")
async def upload_status(
    upload_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    upload = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    return cast(dict[str, Any], upload)


@router.get("/{upload_id}/extracted")
async def extracted_questions(
    upload_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    upload = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    return {
        "id": upload_id,
        "status": upload["status"],
        "pages": upload.get("pages", []),
        "questions": upload.get("extracted_questions", []),
    }


@router.get("/jobs/{job_id}")
async def job_status(
    job_id: str,
    user: UserDep,
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
) -> dict[str, Any]:
    job = await db.jobs.find_one({"id": job_id}, {"_id": 0})
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return cast(dict[str, Any], job)
