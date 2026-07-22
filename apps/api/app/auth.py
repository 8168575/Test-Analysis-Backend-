from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any, cast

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

    email = claims.get("email") or claims.get("email_address")
    existing = await db.users.find_one({"clerk_id": clerk_id}, {"_id": 0})
    if existing is None:
        roles = ["student", "creator"]
        if email and str(email).lower() in settings.admin_email_set:
            roles.extend(["reviewer", "admin"])
        existing = {
            "id": clerk_id,
            "clerk_id": clerk_id,
            "email": email,
            "name": claims.get("name") or claims.get("first_name") or "Student",
            "roles": roles,
            "created_at": datetime.now(UTC),
        }
        await db.users.insert_one(existing.copy())
    return CurrentUser.model_validate(existing)


UserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_roles(*allowed: str):  # type: ignore[no-untyped-def]
    async def dependency(user: UserDep) -> CurrentUser:
        if not user.can(*allowed):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user

    return dependency
