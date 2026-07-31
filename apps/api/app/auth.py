from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any, cast
from urllib.parse import quote

import httpx
import jwt
from fastapi import Depends, Header, HTTPException, status
from jwt import PyJWKClient
from pydantic import BaseModel
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings, get_settings
from app.database import get_database


class CurrentUser(BaseModel):
    id: str
    clerk_id: str
    email: str | None = None
    name: str
    roles: list[str]

    def can(self, *roles: str) -> bool:
        return bool(set(self.roles).intersection(roles))


@lru_cache
def _jwk_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_keys=True)


def _verify_token(token: str, settings: Settings) -> dict[str, Any]:
    if not settings.clerk_jwks_url or not settings.clerk_issuer:
        raise HTTPException(status_code=503, detail="Clerk authentication is not configured")
    try:
        signing_key = _jwk_client(settings.clerk_jwks_url).get_signing_key_from_jwt(token)
        options = {"verify_aud": bool(settings.clerk_audience)}
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.clerk_audience or None,
            issuer=settings.clerk_issuer,
            options=cast(Any, options),
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session token"
        ) from exc


def _clerk_identity_from_payload(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    primary_id = payload.get("primary_email_address_id")
    addresses = payload.get("email_addresses") or []
    primary = next(
        (
            address
            for address in addresses
            if isinstance(address, dict) and address.get("id") == primary_id
        ),
        None,
    )
    if primary is None:
        primary = next((address for address in addresses if isinstance(address, dict)), None)
    email = primary.get("email_address") if primary else None
    name_parts = [
        str(part).strip()
        for part in (payload.get("first_name"), payload.get("last_name"))
        if part and str(part).strip()
    ]
    name = " ".join(name_parts) or payload.get("username")
    return (
        str(email).strip().lower() if email else None,
        str(name).strip() if name else None,
    )


async def _fetch_clerk_identity(
    clerk_id: str, settings: Settings
) -> tuple[str | None, str | None]:
    if not settings.clerk_secret_key:
        return None, None
    url = f"{settings.clerk_api_url.rstrip('/')}/v1/users/{quote(clerk_id, safe='')}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                url, headers={"Authorization": f"Bearer {settings.clerk_secret_key}"}
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503, detail="Unable to synchronize the Clerk user profile"
        ) from exc
    payload = response.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=503, detail="Clerk returned an invalid user profile")
    return _clerk_identity_from_payload(payload)


def _roles_for(email: str | None, settings: Settings) -> list[str]:
    roles = ["student", "creator"]
    if email and email in settings.admin_email_set:
        roles.extend(["reviewer", "admin"])
    return roles


async def get_current_user(
    db: Annotated[AsyncDatabase[Any], Depends(get_database)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    if settings.auth_disabled:
        clerk_id = x_dev_user or "student-demo"
        claims: dict[str, Any] = {
            "sub": clerk_id,
            "email": "admin@example.com" if clerk_id == "admin-demo" else f"{clerk_id}@example.com",
            "name": "Demo Admin" if clerk_id == "admin-demo" else "Demo Student",
        }
    else:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Authentication required")
        claims = _verify_token(authorization.removeprefix("Bearer ").strip(), settings)
        clerk_id = str(claims["sub"])

    email_value = claims.get("email") or claims.get("email_address")
    email = str(email_value).strip().lower() if email_value else None
    name_value = claims.get("name") or claims.get("first_name")
    name = str(name_value).strip() if name_value else None
    if not settings.auth_disabled and (not email or not name):
        clerk_email, clerk_name = await _fetch_clerk_identity(clerk_id, settings)
        email = email or clerk_email
        name = name or clerk_name

    existing = await db.users.find_one({"clerk_id": clerk_id}, {"_id": 0})
    roles = _roles_for(email, settings)
    identity = {
        "email": email,
        "name": name or "Student",
        "roles": roles,
        "updated_at": datetime.now(UTC),
    }
    if existing is None:
        existing = {
            "id": clerk_id,
            "clerk_id": clerk_id,
            **identity,
            "created_at": datetime.now(UTC),
        }
        await db.users.insert_one(existing.copy())
    else:
        await db.users.update_one({"clerk_id": clerk_id}, {"$set": identity})
        existing = {**existing, **identity}
    return CurrentUser.model_validate(existing)


UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_roles(*allowed: str):  # type: ignore[no-untyped-def]
    async def dependency(user: UserDep) -> CurrentUser:
        if not user.can(*allowed):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user

    return dependency
