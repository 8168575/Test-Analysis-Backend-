from __future__ import annotations

import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import lifespan
from app.routers import admin, analytics, attempts, catalog, content, health, uploads, users

settings = get_settings()
if settings.sentry_dsn:
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.app_env, traces_sample_rate=0.1)

app = FastAPI(
    title="MockReady API",
    version="0.1.0",
    docs_url="/docs" if settings.app_env != "production" else None,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Dev-User"],
)

for router in (
    health.router,
    users.router,
    catalog.router,
    content.router,
    attempts.router,
    uploads.router,
    analytics.router,
    admin.router,
):
    app.include_router(router, prefix=settings.api_prefix)
