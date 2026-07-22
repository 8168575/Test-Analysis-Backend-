# Test Analysis Backend

FastAPI backend and MongoDB worker services for the MockReady competitive-exam platform.

The service implements versioned MCQ, MSQ, TITA, subjective, and passage questions; immutable
attempt snapshots; +3/−1 MCQ scoring; exact-set MSQ scoring; +3/0 TITA scoring; provisional Gemini
grading; OCR/PDF extraction; moderation; analytics; leaderboards; reports; and offline-attempt sync.

## Local development

1. Copy `.env.example` to `.env`.
2. Run `docker compose up --build` for MongoDB, Redis, the API, and worker.
3. Open `http://localhost:8000/docs` and verify
   `http://localhost:8000/api/v1/health/ready`.

Development authentication is enabled by default. Send `X-Dev-User: student-demo` or
`X-Dev-User: admin-demo`; production uses verified Clerk bearer tokens.

Apply the versioned MongoDB validator migration before the first non-development deployment:

```bash
docker compose run --rm api python migrations/001_initial.py
```

## Verification

```bash
docker compose run --rm api pytest
docker compose run --rm api ruff check app tests
docker compose run --rm api mypy app
```

See `docs/deployment.md` for Render, MongoDB Atlas, Cloudinary, Clerk, and Gemini configuration. Set
`FRONTEND_ORIGINS` to the frontend URL after it is deployed.
