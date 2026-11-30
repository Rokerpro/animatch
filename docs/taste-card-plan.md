# Taste Card + Compatibility Plan

## Goal
Add a no-signup way for AniMatch to spread. A user pastes a MAL username and gets a shareable Taste Card with an archetype, a light roast, their most unusual opinion and 5 lesser-known picks. A Compatibility page takes two usernames and shows a match % and a "watch together" list. Each card gets its own permanent link and preview image so every share brings in new visitors.

## Scope / affected areas
- **Backend**
  - `services/mal_api.py`: reuse `fetch_user_anime_list` (the public import that needs no login).
  - `recs/engine.py`: reuse `build_taste_vector`, `recommend_from_profile` and `mmr_rerank`.
  - `recs/explain.py`: reuse `shared_salient_features`.
  - `services/maturity.py`: the adult-content filter must run on the server for every pick.
  - `services/natural_language.py`: reuse its Gemini setup to write the archetype, roast and summary.
  - New: `models/taste_card.py`, plus an Alembic migration that adds a `taste_cards` table (slug, mal_username, payload JSON, created_at, kind = card | compat).
  - New: `services/taste_card.py`, `api/cards.py`, `schemas/taste_card.py`.
- **Frontend**
  - New pages `TasteCardPage.tsx` (`/card`, `/card/:slug`) and `CompatPage.tsx` (`/match`, `/match/:slug`).
  - Add the routes in `App.tsx` and a call to action on the landing page.
- **Sharing**
  - Server-rendered preview tags (`og:image`) at `/api/cards/:slug/og.png`, drawn with Pillow in the Graphite/Lavender theme.

## Approach
1. **Taste analysis (deterministic, no LLM)**
   - Build a taste vector from the imported MAL list.
   - Pick the top genres and tags.
   - "Unusual opinion": the title where the user's score differs most from the AniList mean score.
   - Lesser-known picks: `recommend_from_profile` limited to low-popularity titles, then `mmr_rerank` for variety, then the adult-content filter.
2. **Archetype + roast**
   - One Gemini call with a structured-output schema (archetype name, 2-sentence playful roast, tagline).
   - Retry briefly on failure, then fall back to a deterministic template keyed on the top genres.
3. **Compatibility %**
   - Cosine similarity of the two taste vectors, plus how much their rated titles overlap and agree, mapped to 0-100.
   - "Watch together": unwatched titles scored by the lower of the two users' predicted scores.
   - Shared favorites and the biggest disagreement.
4. **Saving and caching**
   - Save each result under a short slug, with a TTL cache by username (24h) to keep MAL and Gemini usage down.
   - Rate-limit per IP, reusing the `NL_DAILY_LIMIT` style of limit.
5. **API**
   - `POST /api/cards {mal_username}`
   - `POST /api/compat {a, b}`
   - `GET /api/cards/:slug`
   - `GET /api/cards/:slug/og.png`
6. **Frontend**
   - Username form, loading state, then the card (real AniList covers tinted with `coverImage.color`).
   - Buttons: copy link, download PNG, and "compare with a friend" (a `/match` link with your name pre-filled).
   - Dark theme per AGENTS.md, no emojis.
7. **Landing call to action**: a hero button "Get your Taste Card" and a secondary "Check compatibility".
8. **Tests** (pytest + vitest), then lint, then commit in small steps.

## Validation
- **pytest**
  - Analysis maths with fixed MAL lists: archetype input, unusual-opinion pick, compatibility symmetry and range, identical lists = 100.
  - Adult titles never appear in picks.
  - Gemini fallback path (mocked failure).
  - Slug round-trip, cache hit, rate limit returns 429.
  - `og.png` returns a valid PNG.
- **vitest**: the form submits, the card renders its fields, the copy-link button works, error states show.
- **Manual**: `make dev`, generate a card for a real public MAL username, open `/card/:slug` in a fresh session, check the og tags with curl.
- `make lint` and `make test` pass.

## Open questions / decisions
- Is the AniList username import in scope, or only MAL? (Default: MAL only for v1.)
- Roast tone: playful but never mean.
- Preview image drawn on the server with Pillow (default) or with a headless browser (heavier).
- Cards stay up permanently, with a refresh button (default).
- Mock the Card page in Penpot before building it?
