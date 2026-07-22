# Backend deployment

## MongoDB Atlas

Create an M0 cluster in the closest suitable region and a least-privilege database user. Set the
resulting `mongodb+srv://` connection string as `MONGODB_URI` on both Render services. Never commit
the URI. Run `python migrations/001_initial.py` once before accepting production traffic.

## Clerk

Create a production Clerk application with email and Google enabled. Configure its issuer, JWKS URL,
and audience on Render, and set `AUTH_DISABLED=false`. Add the eventual frontend domain as an
authorized party and set the same exact origin in `FRONTEND_ORIGINS`.

## Cloudflare R2

Create a private bucket and an object read/write API token limited to that bucket. Add a CORS policy
allowing `PUT`, `GET`, and `HEAD` only from the deployed frontend origin. Copy the account ID, access
key, secret, and bucket name into both Render services.

## Gemini

Create a free Google AI Studio key and set `GEMINI_API_KEY` only on the Render worker. Subjective
grading remains retryable when quota is unavailable and low-confidence grades enter moderation.

## Render

Create a Blueprint from `render.yaml` and provide every variable marked `sync: false`. The API and
worker must use the same Atlas database and R2 bucket. Set `FRONTEND_ORIGINS` after the frontend URL
is available, then confirm `/api/v1/health/ready` returns `ready`.

## Backend smoke test

Authenticate, create each question type, create and start a private mock, save answers, and submit.
Verify MCQ +3/−1, MSQ exact-set +3/−1/0, TITA +3/0, duplicate-save idempotency, subjective review,
publication permissions, a small PDF extraction job, leaderboard exclusion for offline attempts, and
PDF result export.
