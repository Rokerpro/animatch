# AniMatch

Name one anime you love and AniMatch finds shows with the same feel, then tells you why each one fits.

![AniMatch landing page](docs/screenshots/home.png)

## The idea

Most recommenders hand you a list and no reason. AniMatch starts from one title you already love, ranks the rest of the catalog by how much it shares with it (genres, tags, themes), and shows the reason next to every result, so you can judge a suggestion yourself instead of trusting it.

The same engine also works from a short quiz, from your own ratings, or from your MyAnimeList history. An AI layer only turns free text such as "cozy but short" into filters. The ranking itself is plain, inspectable code.

What it does today:

- **Similar titles.** Pick an anime you liked and get ranked matches, each with a "why this was recommended" line built from shared genres, tags and themes.
- **Mood quiz.** A short quiz for when you can't think of a title.
- **Taste profile.** Rate titles 1-10 or import your MyAnimeList list (username or XML export) and get a personal "For you" page.
- **Natural-language box.** Type something like "cozy but short" and a Gemini model turns it into filters. Limited to a few requests per user per week.
- **Mature content stays hidden by default.** The server filters it out. The UI toggle only asks the server to stop doing that.

![Anime detail page](docs/screenshots/detail.png)

![Browse page](docs/screenshots/browse.png)

![Quiz page](docs/screenshots/quiz.png)

## Problems and struggles

- **AniList's rate limit.** AniList allows about 90 requests a minute, so the app can't query it while a user waits. The catalog is synced into the local database by a resumable command, and every page reads from there.
- **Mature content.** Hiding titles flagged `isAdult` was easy. Titles carrying an adult tag were not: one adult tag at a low rank would hide a harmless show. I added `MATURE_TAG_MIN_RANK` so a tag only counts when it is prominent for that title, and made the server apply the filter everywhere (search, recommendations, the AI box), not just the UI.
- **Recommendations that look right.** Early rankings were technically similar but felt wrong. Same-studio shows such as Ghibli films did not cluster, and one tag could drag a result off course. I kept notes in `docs/recs-tuning.md` and ran quiz evaluations (`docs/scratch/`) to tune weights.
- **Importing from MyAnimeList.** MAL and AniList use different ids, so every imported entry has to be matched through AniList's `idMal` field, and unmatched entries are reported back to the user. Public lists come from Jikan, which also rate-limits.
- **Security details.** CSRF protection had to cover the quiz profile save, and the auth rate limiter must trust `X-Forwarded-For` only from configured proxies, or anyone could dodge the limit by faking the header.
- **Deploying on free tiers.** Render's free plan has no pre-deploy hook, so migrations run from a start script on every boot. A suspended free Postgres database also left dead pooled connections, so connections are now pinged before use.
- **The redesign.** I rebuilt every page once with a new look, using each cover's own colour as the accent.
## Tech stack

| Layer | What I used |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2 |
| Database | SQLite locally, PostgreSQL in production |
| Frontend | React 18, TypeScript (strict), Vite, Tailwind CSS, React Router, TanStack Query |
| Data | AniList GraphQL API (catalog), Jikan and the MAL API (list import) |
| AI | Google Gemini through the `google-genai` SDK, behind a small `LLMProvider` interface |
| Auth | Argon2 password hashing, JWT in an httpOnly cookie, CSRF double-submit, optional Google OAuth |
| Tests | pytest and httpx (backend), Vitest and React Testing Library (frontend) |
| Tooling | ruff, black, eslint, prettier, a Makefile |
| Deploy | Docker, Render (API), Cloudflare Pages (frontend) |

More detail on the design is in `docs/architecture.md` and `docs/design.md`.

## AI disclosure

This project was built with Claude Code (Anthropic's coding assistant), which wrote or helped write a large share of the code, tests and docs. The project instructions it worked from are in `CLAUDE.md` and `AGENTS.md`. The Gemini model is also an AI feature of the product itself, used only for the natural-language box. This README was drafted with Claude Code's help.

## Setup

You need Python 3.11+, Node.js 20+ and `make`.

```bash
git clone https://github.com/Rokerpro/animatch.git
cd animatch

# 1. Install backend (creates backend/.venv) and frontend dependencies
make install

# 2. Create the backend config. The backend reads backend/.env
cp .env.example backend/.env
```

Open `backend/.env` and change `JWT_SECRET_KEY` to a long random string. Everything else works with the defaults. `GEMINI_API_KEY` is optional: without it the natural-language box is hidden.

```bash
# 3. Create the database tables
cd backend && .venv/bin/alembic upgrade head

# 4. Fill the catalog from AniList (about 1000 titles, takes a few minutes
#    because of AniList's rate limit)
.venv/bin/python -m app.cli sync-catalog --limit 1000
cd ..

# 5. Start the API and the frontend together
make dev
```

Open http://localhost:5173. The API runs on http://localhost:8000 (health check at `/api/health`). If port 5173 is taken, Vite picks the next free one and prints it.

Run the tests and linters with `make test` and `make lint`.

### Optional features

- **Natural-language box:** put a key from Google AI Studio in `GEMINI_API_KEY`. The default limit is 3 requests per user per 7 days, set by `NL_WEEKLY_LIMIT`.
- **MAL username import:** register an app at https://myanimelist.net/apiconfig and put its Client ID in `MAL_CLIENT_ID`. Without it, users can still upload a MAL XML export.
- **Google sign-in:** see the next section.

### Google OAuth (optional)

Email and password sign-in works without Google credentials. To enable Google sign-in:

1. Open the [Google Cloud Console credentials page](https://console.cloud.google.com/apis/credentials).
2. Create an **OAuth 2.0 Client ID** of type **Web application**.
3. Under **Authorized redirect URIs**, add `http://localhost:8000/api/auth/google/callback` (and your production URL if you deploy).
4. Put the client id and secret in `backend/.env`:
   ```env
   GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your-google-client-secret
   GOOGLE_REDIRECT_URI=http://localhost:8000/api/auth/google/callback
   FRONTEND_URL=http://localhost:5173
   ```

### Docker

```bash
docker compose up --build
```

API on http://localhost:8000/api/health, frontend on http://localhost:3000.

---

## Accounts and authentication

- **Passwords:** Argon2 hashing, minimum 10 characters, common weak passwords rejected, and a dummy hash check for unknown emails so response time does not reveal which accounts exist.
- **Sessions:** a signed HS256 JWT in an `httpOnly`, `SameSite=Lax` cookie (`Secure` in production).
- **CSRF:** double-submit cookie (`csrf_token` cookie plus `X-CSRF-Token` header) on every `POST`, `PATCH` and `DELETE`.
- **Rate limiting:** sliding window on login and registration, per IP and per email, with lockout and `Retry-After`.
- **Google linking:** only when Google reports `email_verified == True`.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/auth/register` | Register with email and password |
| `POST` | `/api/auth/login` | Log in |
| `POST` | `/api/auth/logout` | Log out and clear cookies |
| `GET` | `/api/auth/csrf` | Get or refresh a CSRF token |
| `GET` | `/api/auth/me` | Current user |
| `PATCH` | `/api/auth/me` | Update `display_name` and `show_mature` |
| `DELETE` | `/api/auth/me` | Delete the account and all its data |
| `GET` | `/api/auth/google/login` | Start Google OAuth |
| `GET` | `/api/auth/google/callback` | OAuth callback |

## Testing and code quality

```bash
make test     # pytest + vitest
make lint     # ruff, black, eslint, prettier
make format   # autoformat everything
```

## Recommendation event log

Signed-in users' recommendation impressions, detail views, list changes and "not interested" marks are stored in `rec_events` as training data for future models. Signed-out requests are not logged. Set `REC_EVENTS_ENABLED=false` to stop logging.

```bash
# Run daily: deletes events older than REC_EVENTS_RETENTION_DAYS (default 365)
cd backend && .venv/bin/python -m app.cli purge-rec-events
# Training snapshot as JSON Lines, with pseudonymous user ids
cd backend && .venv/bin/python -m app.cli export-rec-events --out events.jsonl
# Full snapshot for model training: catalog, lists, events and manifest.json.
# Mature titles are left out of every file.
cd backend && .venv/bin/python -m app.cli export-training-snapshot --out training-snapshot
```

Set `REC_EXPORT_SALT` to a long random value so pseudonymous ids in exports stay the same when `JWT_SECRET_KEY` is rotated. Snapshots and model files are gitignored and excluded from Docker images. Model training is not part of this repository.

Similar titles and "for you" can optionally be re-ranked by an external scoring service. Set `REC_ML_URL` (and `REC_ML_TOKEN` if the service needs one). The app sends the candidates it already picked (for "for you", its top `REC_ML_RANK_POOL`, default 300, with the user's list) and mixes the returned scores into its own, so the service can never add a title the app would hide. On any error or after `REC_ML_TIMEOUT_SECONDS` (default 0.3) the built-in ranking is used, and the service is skipped for `REC_ML_COOLDOWN_SECONDS` (default 30). Impressions ranked with the service carry its model version in `engine_version`.

## Repository layout

```text
backend/    FastAPI app (app/api, app/core, app/models, app/recs, app/services), Alembic migrations, tests
frontend/   React app (src/api, src/components, src/pages), Vitest tests
docs/       Architecture notes, tuning notes, screenshots
Makefile    install, dev, test, lint, format, build
```
