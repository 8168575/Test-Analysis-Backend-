from app.auth import _clerk_identity_from_payload, _roles_for
from app.config import Settings


def test_clerk_identity_uses_primary_email_and_full_name() -> None:
    email, name = _clerk_identity_from_payload(
        {
            "primary_email_address_id": "email-primary",
            "email_addresses": [
                {"id": "email-other", "email_address": "other@example.com"},
                {"id": "email-primary", "email_address": "ADMIN@Example.com"},
            ],
            "first_name": "Demo",
            "last_name": "Administrator",
        }
    )

    assert email == "admin@example.com"
    assert name == "Demo Administrator"


def test_admin_email_receives_reviewer_and_admin_roles() -> None:
    settings = Settings(admin_emails="admin@example.com, owner@example.com")

    assert _roles_for("admin@example.com", settings) == [
        "student",
        "creator",
        "reviewer",
        "admin",
    ]
    assert _roles_for("student@example.com", settings) == ["student", "creator"]
