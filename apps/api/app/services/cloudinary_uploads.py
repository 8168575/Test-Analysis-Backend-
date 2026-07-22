from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import cloudinary.api  # type: ignore[import-untyped]
import cloudinary.utils  # type: ignore[import-untyped]
import httpx

from app.config import Settings

ALLOWED_CLOUDINARY_FORMATS = {
    "application/pdf": {"pdf"},
    "image/png": {"png"},
    "image/jpeg": {"jpg", "jpeg"},
}


class CloudinaryAssetError(RuntimeError):
    """Raised when a reserved upload cannot be safely accepted."""


def _credentials(settings: Settings) -> dict[str, str]:
    if not settings.cloudinary_configured:
        raise CloudinaryAssetError("Cloudinary is not configured")
    return {
        "cloud_name": settings.cloudinary_cloud_name,
        "api_key": settings.cloudinary_api_key,
        "api_secret": settings.cloudinary_api_secret,
    }


def build_signed_upload(
    public_id: str, settings: Settings, *, timestamp: int | None = None
) -> dict[str, Any]:
    credentials = _credentials(settings)
    signed_at = int(time.time()) if timestamp is None else timestamp
    signed_parameters: dict[str, Any] = {
        "allowed_formats": "pdf,png,jpg,jpeg",
        "overwrite": "false",
        "public_id": public_id,
        "timestamp": signed_at,
        "type": "private",
    }
    signature = cloudinary.utils.api_sign_request(
        signed_parameters, credentials["api_secret"]
    )
    return {
        "upload_url": (
            f"https://api.cloudinary.com/v1_1/{credentials['cloud_name']}/image/upload"
        ),
        "fields": {
            **signed_parameters,
            "api_key": credentials["api_key"],
            "signature": signature,
        },
        "expires_at": signed_at + 600,
    }


def validate_cloudinary_asset(
    asset: dict[str, Any],
    *,
    public_id: str,
    content_type: str,
    expected_size: int,
) -> dict[str, Any]:
    if asset.get("public_id") != public_id:
        raise CloudinaryAssetError("Cloudinary returned an unexpected asset identifier")
    if asset.get("resource_type") != "image" or asset.get("type") != "private":
        raise CloudinaryAssetError("The uploaded asset is not private")
    if asset.get("format") not in ALLOWED_CLOUDINARY_FORMATS.get(content_type, set()):
        raise CloudinaryAssetError("Uploaded format does not match the reservation")
    if asset.get("bytes") != expected_size:
        raise CloudinaryAssetError("Uploaded size does not match the reservation")
    if not asset.get("asset_id") or not asset.get("version"):
        raise CloudinaryAssetError("Cloudinary returned incomplete asset metadata")
    return asset


async def verify_cloudinary_asset(
    *,
    public_id: str,
    content_type: str,
    expected_size: int,
    settings: Settings,
) -> dict[str, Any]:
    credentials = _credentials(settings)
    try:
        asset = await asyncio.to_thread(
            cloudinary.api.resource,
            public_id,
            resource_type="image",
            type="private",
            **credentials,
        )
    except Exception as exc:
        raise CloudinaryAssetError("The private Cloudinary upload could not be verified") from exc
    if not isinstance(asset, dict):
        raise CloudinaryAssetError("Cloudinary returned an invalid response")
    return validate_cloudinary_asset(
        asset,
        public_id=public_id,
        content_type=content_type,
        expected_size=expected_size,
    )


async def download_cloudinary_asset(
    *,
    public_id: str,
    asset_format: str,
    destination: Path,
    settings: Settings,
) -> None:
    credentials = _credentials(settings)
    url = cloudinary.utils.private_download_url(
        public_id,
        asset_format,
        resource_type="image",
        type="private",
        expires_at=int(time.time()) + 300,
        **credentials,
    )
    total = 0
    async with (
        httpx.AsyncClient(follow_redirects=True, timeout=60) as client,
        client.stream("GET", url) as response,
    ):
        response.raise_for_status()
        with destination.open("wb") as output:
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > settings.max_upload_bytes:
                    raise CloudinaryAssetError(
                        "Downloaded asset exceeds the configured size limit"
                    )
                output.write(chunk)
