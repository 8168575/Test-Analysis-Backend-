# Backend deployment

## MongoDB Atlas

Create an M0 cluster in the closest suitable region and a least-privilege database user. Set the
resulting `mongodb+srv://` connection string as `MONGODB_URI` on both Render services. Never commit
the URI. Run `python migrations/001_initial.py` once before accepting production traffic.

## Clerk

Create a production Clerk application with email and Google enabled. Configure its issuer, JWKS URL,
audience, and a rotated server secret on Render, and set `AUTH_DISABLED=false`. Set `ADMIN_EMAILS`
to the comma-separated emails that should receive reviewer/admin roles. Add the eventual frontend
domain as an authorized party and set the same exact origin in `FRONTEND_ORIGINS`.

## Cloudinary

Create a free Cloudinary product environment and copy its cloud name, API key, and API secret into
both Render services. The backend returns a signed browser upload target with a fixed private public
ID and accepts completion for ten minutes; the API secret must never be sent to the frontend. The
frontend must submit a `multipart/form-data` POST containing the returned `fields` plus the file,
then call the completion endpoint. Completion verifies the private asset's ID, format, and exact
size before OCR is queued.

## Gemini

Create a free Google AI Studio key and set `GEMINI_API_KEY` only on the Render worker. Subjective
grading remains retryable when quota is unavailable and low-confidence grades enter moderation.

## Render

Create a Blueprint from `render.yaml` and provide every variable marked `sync: false`. The API and
worker must use the same Atlas database and Cloudinary product environment. Set `FRONTEND_ORIGINS`
after the frontend URL is available, then confirm `/api/v1/health/ready` returns `ready`.

## Backend smoke test

Authenticate, create each question type, create and start a private mock, save answers, and submit.
Verify MCQ +3/−1, MSQ exact-set +3/−1/0, TITA +3/0, duplicate-save idempotency, subjective review,
publication permissions, a small PDF extraction job, leaderboard exclusion for offline attempts, and
PDF result export.
