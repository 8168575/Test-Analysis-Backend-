from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.auth import UserDep
from app.config import Settings, get_settings
from app.database import get_database
from app.services.cloudinary_uploads import (
    CloudinaryAssetError,
    build_signed_upload,
    verify_cloudinary_asset,
)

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
    if settings.app_env == "production" and not settings.cloudinary_configured:
        raise HTTPException(status_code=503, detail="Private upload storage is not configured")
    upload_id = f"upload-{uuid4().hex}"
    public_id = f"quarantine/{user.id}/{upload_id}"
    storage_provider = "cloudinary" if settings.cloudinary_configured else "local"
    now = datetime.now(UTC)
    upload_record = {
        "id": upload_id,
        "owner_id": user.id,
        "filename": payload.filename,
        "content_type": payload.content_type,
        "size": payload.size,
        "storage_provider": storage_provider,
        "status": "awaiting_upload",
        "created_at": now,
    }
    if storage_provider == "cloudinary":
        upload_record["cloudinary_public_id"] = public_id
    await db.uploads.insert_one(upload_record)
    if storage_provider == "cloudinary":
        target = build_signed_upload(public_id, settings)
        return {
            "id": upload_id,
            "upload_url": target["upload_url"],
            "method": "POST",
            "headers": {},
            "fields": target["fields"],
            "expires_at": target["expires_at"],
        }
    return {
        "id": upload_id,
        "upload_url": f"{settings.api_prefix}/uploads/local/{upload_id}",
        "method": "POST",
        "headers": {},
        "fields": {},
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
    if upload.get("storage_provider") != "local" or settings.app_env == "production":
        raise HTTPException(status_code=404, detail="Local uploads are disabled")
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
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    upload = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    if upload["status"] not in {"awaiting_upload", "uploaded"}:
        return {"id": upload_id, "status": upload["status"]}
    created_at = upload["created_at"]
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    if upload.get("storage_provider") == "cloudinary" and datetime.now(UTC) > (
        created_at + timedelta(minutes=10)
    ):
        raise HTTPException(status_code=410, detail="Upload reservation expired; request a new one")
    asset_metadata: dict[str, Any] = {}
    if upload.get("storage_provider") == "cloudinary":
        try:
            asset = await verify_cloudinary_asset(
                public_id=upload["cloudinary_public_id"],
                content_type=upload["content_type"],
                expected_size=upload["size"],
                settings=settings,
            )
        except CloudinaryAssetError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        asset_metadata = {
            "cloudinary_asset_id": asset["asset_id"],
            "cloudinary_format": asset["format"],
            "cloudinary_version": asset["version"],
        }
    elif upload.get("storage_provider") != "local":
        raise HTTPException(status_code=422, detail="Unsupported upload storage provider")
    now = datetime.now(UTC)
    claimed = await db.uploads.find_one_and_update(
        {
            "id": upload_id,
            "owner_id": user.id,
            "status": {"$in": ["awaiting_upload", "uploaded"]},
        },
        {"$set": {"status": "queued", "queued_at": now, **asset_metadata}},
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    if not claimed:
        current = await db.uploads.find_one({"id": upload_id, "owner_id": user.id}, {"_id": 0})
        if not current:
            raise HTTPException(status_code=404, detail="Upload not found")
        return {"id": upload_id, "status": current["status"]}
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
