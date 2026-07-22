import pytest

from app.config import Settings
from app.services.cloudinary_uploads import (
    CloudinaryAssetError,
    build_signed_upload,
    validate_cloudinary_asset,
)


def cloudinary_settings() -> Settings:
    return Settings(
        cloudinary_cloud_name="demo-cloud",
        cloudinary_api_key="public-key",
        cloudinary_api_secret="private-secret",
    )


def test_signed_upload_is_private_and_bound_to_public_id() -> None:
    target = build_signed_upload(
        "quarantine/user-1/upload-1", cloudinary_settings(), timestamp=1_700_000_000
    )

    assert target["upload_url"] == "https://api.cloudinary.com/v1_1/demo-cloud/image/upload"
    assert target["expires_at"] == 1_700_000_600
    assert target["fields"]["public_id"] == "quarantine/user-1/upload-1"
    assert target["fields"]["type"] == "private"
    assert target["fields"]["overwrite"] == "false"
    assert target["fields"]["api_key"] == "public-key"
    assert target["fields"]["signature"]
    assert "private-secret" not in target["fields"].values()


def test_cloudinary_asset_validation_accepts_matching_private_pdf() -> None:
    asset = {
        "asset_id": "asset-1",
        "public_id": "quarantine/user-1/upload-1",
        "resource_type": "image",
        "type": "private",
        "format": "pdf",
        "bytes": 1234,
        "version": 42,
    }

    assert validate_cloudinary_asset(
        asset,
        public_id="quarantine/user-1/upload-1",
        content_type="application/pdf",
        expected_size=1234,
    ) == asset


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("public_id", "quarantine/another-user/upload-1"),
        ("type", "upload"),
        ("format", "exe"),
        ("bytes", 9999),
    ],
)
def test_cloudinary_asset_validation_rejects_mismatch(field: str, value: object) -> None:
    asset = {
        "asset_id": "asset-1",
        "public_id": "quarantine/user-1/upload-1",
        "resource_type": "image",
        "type": "private",
        "format": "pdf",
        "bytes": 1234,
        "version": 42,
    }
    asset[field] = value

    with pytest.raises(CloudinaryAssetError):
        validate_cloudinary_asset(
            asset,
            public_id="quarantine/user-1/upload-1",
            content_type="application/pdf",
            expected_size=1234,
        )
