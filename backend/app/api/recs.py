"""Recommendation API endpoints.

Endpoints:
- GET /api/quiz: Returns the public quiz questions.
- POST /api/recs/quiz: Takes quiz answers, generates recommendations, and stores quiz prior for logged-in users.
- GET /api/recs/similar/{anime_id}: Seed similarity recommendations (pure for logged-out, blended for logged-in).
- GET /api/recs/me: Personalised recommendations based on user profile.
- GET /api/recs/pick: One title to watch from the user's planning list.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user, get_optional_user, verify_csrf
from app.core.config import settings
from app.core.throttle import throttle
from app.core.ttl_cache import TTLCache
from app.db.session import get_db
from app.models.list_entry import ListEntry
from app.models.natural_language_usage import NaturalLanguageUsage
from app.models.rec_feedback import RecFeedback
from app.models.user import User
from app.recs.engine import (
    MatureSeedError,
    build_taste_vector,
    pick_planned,
    recommend_from_profile,
    recommend_from_quiz,
    recommend_from_start,
    recommend_similar,
)
from app.recs.ml_client import get_ml_scorer
from app.recs.quiz import build_quiz_vector, get_quiz_questions
from app.recs.schemas import (
    NaturalLanguageRequest,
    NaturalLanguageResponse,
    NaturalLanguageUnderstood,
    NewRecommendationsRequest,
    NewRecommendationsResponse,
    PreviousNaturalLanguageState,
    QuizAnswerRequest,
    QuizResponse,
    RecFeedbackResponse,
    RecResult,
    RecStartRequest,
    UnderstoodQuizAnswer,
    UnderstoodSeedTitle,
)
from app.recs.vectors import VectorIndex, get_index, get_index_version
from app.schemas.errors import ApiErrorResponse
from app.services.natural_language import (
    GeminiUnavailable,
    resolve_seed_title,
    translate_request,
)
from app.services.rec_events import action_row, impression_rows, record_events

logger = logging.getLogger(__name__)

# Similar-title results without a taste profile depend only on the request and the
# index, so they are cached. The index version is part of the key, so a rebuilt
# index never serves stale results.
# Values keep the engine version that produced them, for impression logging.
_similar_cache: TTLCache[tuple[list[RecResult], str]] = TTLCache(
    max_entries=512, ttl_seconds=600
)

router = APIRouter(
    tags=["recommendations"],
    dependencies=[Depends(throttle("recs", "RATE_LIMIT_RECS_PER_MINUTE"))],
)


def _error_response(status_code: int, detail: str, code: str) -> JSONResponse:
    """Return the shared error shape with a stable machine-readable code."""
    return JSONResponse(
        status_code=status_code,
        content=ApiErrorResponse(detail=detail, code=code).model_dump(),
    )


async def _take_natural_language_quota(db: AsyncSession, user_id: int) -> bool:
    """Count a request against the rolling 7-UTC-day quota; False once exhausted."""
    today = datetime.now(UTC).date()
    used = await db.scalar(
        select(func.coalesce(func.sum(NaturalLanguageUsage.request_count), 0)).where(
            NaturalLanguageUsage.user_id == user_id,
            NaturalLanguageUsage.usage_date > today - timedelta(days=7),
        )
    )
    if used >= settings.NL_WEEKLY_LIMIT:
        return False
    row = await db.scalar(
        select(NaturalLanguageUsage).where(
            NaturalLanguageUsage.user_id == user_id,
            NaturalLanguageUsage.usage_date == today,
        )
    )
    if row is not None:
        row.request_count += 1
    else:
        row = NaturalLanguageUsage(user_id=user_id, usage_date=today, request_count=1)
        db.add(row)
    await db.commit()
    return True


async def load_hidden_ids(db: AsyncSession, user_id: int) -> set[int]:
    """Return titles the user marked "not interested"."""
    rows = await db.execute(
        select(RecFeedback.anime_id).where(RecFeedback.user_id == user_id)
    )
    return set(rows.scalars().all())


@router.post(
    "/recs/ask",
    response_model=NaturalLanguageResponse,
    responses={
        401: {"model": ApiErrorResponse, "description": "Unauthenticated."},
        403: {"model": ApiErrorResponse, "description": "CSRF validation failed."},
        422: {"model": ApiErrorResponse, "description": "Invalid request."},
        429: {"model": ApiErrorResponse, "description": "Daily request limit reached."},
        503: {
            "model": ApiErrorResponse,
            "description": "Natural-language service unavailable.",
        },
    },
)
async def post_recommendation_request(
    payload: NaturalLanguageRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
    n: Annotated[int, Query(ge=1, le=50)] = settings.REC_DEFAULT_N,
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> NaturalLanguageResponse | JSONResponse:
    """Translate a request into inputs for the existing recommendation engine."""
    if not settings.GEMINI_API_KEY.strip():
        return _error_response(
            503,
            "Natural-language recommendations are not configured.",
            "natural_language_unavailable",
        )
    if not await _take_natural_language_quota(db, current_user.id):
        return _error_response(
            429,
            "Weekly natural-language request limit reached. Try again later this week.",
            "natural_language_weekly_limit",
        )
    try:
        translated = await translate_request(
            payload.text,
            payload.previous.model_dump() if payload.previous else None,
        )
    except GeminiUnavailable:
        return _error_response(
            503,
            "Natural-language recommendations are temporarily unavailable.",
            "natural_language_provider_unavailable",
        )

    quiz = {question["id"]: question for question in get_quiz_questions()}
    answers = translated["quiz_answers"]
    understood_answers = [
        UnderstoodQuizAnswer(
            question_id=question_id,
            question_label=quiz[question_id]["label"],
            answer_id=answer_id,
            answer_label=next(
                answer["label"]
                for answer in quiz[question_id]["answers"]
                if answer["id"] == answer_id
            ),
        )
        for question_id, answer_id in answers.items()
    ]

    effective_mature = include_mature or current_user.show_mature
    matched: list[UnderstoodSeedTitle] = []
    unmatched: list[str] = []
    seed_ids: list[int] = []
    for title in translated["seed_titles"]:
        anime = await resolve_seed_title(db, title, include_mature=effective_mature)
        if anime is None:
            unmatched.append(title)
        else:
            matched.append(
                UnderstoodSeedTitle(
                    id=anime.id,
                    title=anime.title_english
                    or anime.title_romaji
                    or anime.title_native
                    or title,
                )
            )
            if anime.id not in seed_ids:
                seed_ids.append(anime.id)

    understood = NaturalLanguageUnderstood(
        quiz_answers=understood_answers,
        matched_seed_titles=matched,
        unmatched_seed_titles=unmatched,
    )
    if not answers and not seed_ids:
        return NaturalLanguageResponse(
            results=[],
            understood=understood,
            message="Tell us the mood you want or name a few anime you enjoy.",
        )

    index = get_index()
    results = recommend_from_start(
        quiz_answers=answers or None,
        liked_ids=seed_ids or None,
        n=min(n, settings.REC_MAX_N),
        include_mature=effective_mature,
        index=index,
    )
    await record_events(
        db, impression_rows(current_user.id, "ask", (r.id for r in results))
    )
    return NaturalLanguageResponse(
        results=results,
        understood=understood,
        state=PreviousNaturalLanguageState(
            quiz_answers=answers, seed_titles=translated["seed_titles"]
        ),
    )


@router.post(
    "/recs/new",
    response_model=NewRecommendationsResponse,
    responses={
        401: {"model": ApiErrorResponse, "description": "Unauthenticated."},
        403: {
            "model": ApiErrorResponse,
            "description": "Missing or invalid CSRF token.",
        },
        422: {"model": ApiErrorResponse, "description": "Validation error."},
    },
)
async def post_new_recommendations(
    payload: NewRecommendationsRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
    n: Annotated[int, Query(ge=1, le=50)] = settings.REC_DEFAULT_N,
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> NewRecommendationsResponse:
    """Recommend quiz-matched titles outside the user's existing taste."""
    index = get_index()
    if index.is_empty():
        return NewRecommendationsResponse(results=[], mode="quiz_fallback")

    rows = await db.execute(
        select(ListEntry).where(ListEntry.user_id == current_user.id)
    )
    entries = rows.scalars().all()
    listed_ids = {entry.anime_id for entry in entries}
    hidden_ids = await load_hidden_ids(db, current_user.id)
    user_items: list[dict[str, Any]] = [
        {"anime_id": entry.anime_id, "status": entry.status, "rating": entry.rating}
        for entry in entries
    ]
    # "Not interested" counts like a dropped title: excluded and pushed away from.
    user_items.extend(
        {"anime_id": anime_id, "status": "dropped"}
        for anime_id in hidden_ids
        if anime_id not in listed_ids
    )
    profile = current_user.taste_profile or {}
    liked_ids = list(profile.get("liked_ids", []))
    user_items.extend(
        {"anime_id": anime_id, "status": "completed", "rating": 10}
        for anime_id in liked_ids
        if anime_id not in listed_ids
    )
    known_franchises = {
        record.franchise_id
        for anime_id in listed_ids | hidden_ids
        if (record := index.get(anime_id)) is not None
        and record.franchise_id is not None
    }
    quiz_prior = None
    if profile.get("quiz_prior_vec"):
        quiz_prior = np.asarray(profile["quiz_prior_vec"], dtype=np.float32)
    elif profile.get("quiz_answers"):
        quiz_prior, _, _ = build_quiz_vector(profile["quiz_answers"], index)

    taste_vec = build_taste_vector(user_items, quiz_prior, index)
    has_profile_signal = bool(np.any(taste_vec != 0))
    novelty_weights: dict[str, float] = {}
    if has_profile_signal:
        for pos, name in enumerate(index.all_genres):
            novelty_weights[f"genre:{name}"] = float(taste_vec[index.genre_start + pos])
        for pos, name in enumerate(index.all_tags):
            novelty_weights[f"tag:{name}"] = float(taste_vec[index.tag_start + pos])

    # The discovery ranker learned from lists, so it only runs with a profile signal.
    scorer = get_ml_scorer() if has_profile_signal else None
    run = partial(
        recommend_from_quiz,
        answers=payload.quiz_answers,
        n=min(n, settings.REC_MAX_N),
        include_mature=include_mature or current_user.show_mature,
        index=index,
        exclude_ids=listed_ids | hidden_ids | set(liked_ids),
        exclude_franchise_ids=known_franchises,
        strict_quality_floor=True,
        novelty_weights=novelty_weights if has_profile_signal else None,
        novelty_weight=settings.REC_NEW_NOVELTY_WEIGHT if has_profile_signal else 0.0,
        novelty_reasons=has_profile_signal,
        ml_ranker=scorer.rank_new if scorer else None,
        user_items=user_items,
    )
    # The ranker makes a blocking HTTP call, so keep it off the event loop.
    results = await run_in_threadpool(run) if scorer else run()
    await record_events(
        db,
        impression_rows(
            current_user.id,
            "new",
            (r.id for r in results),
            engine_version=scorer.engine_version() if scorer else None,
        ),
    )
    return NewRecommendationsResponse(
        results=results,
        mode="novelty" if has_profile_signal else "quiz_fallback",
    )


@router.post("/recs/start", response_model=list[RecResult])
async def post_recs_start(payload: RecStartRequest) -> list[RecResult]:
    """Start recommendations from quiz answers and/or liked anime."""
    liked_ids = payload.liked_ids or []
    if not payload.quiz_answers and not liked_ids:
        raise HTTPException(422, "Provide quiz_answers, liked_ids, or both.")
    if len(liked_ids) > 5:
        raise HTTPException(422, "liked_ids may contain at most 5 titles.")
    if len(set(liked_ids)) != len(liked_ids):
        raise HTTPException(422, "liked_ids must not contain duplicates.")
    if payload.match_all and len(liked_ids) < 2:
        raise HTTPException(422, "match_all needs at least 2 liked titles.")
    index = get_index()
    seeds = [index.get(aid) for aid in liked_ids]
    if any(seed is None for seed in seeds):
        raise HTTPException(404, "One or more liked_ids were not found.")
    if (
        any(seed.is_mature for seed in seeds if seed is not None)
        and not payload.include_mature
    ):
        raise HTTPException(404, "Anime not found or is restricted content.")
    seeds_only = not payload.quiz_answers and not payload.match_all
    if seeds_only and len(liked_ids) < 3:
        raise HTTPException(
            422, "At least 3 liked titles from 3 different franchises are required."
        )
    if seeds_only:
        franchise_keys = [
            seed.franchise_id if seed.franchise_id is not None else ("title", seed.id)
            for seed in seeds
            if seed is not None
        ]
        if len(set(franchise_keys)) < 3:
            raise HTTPException(
                422,
                "liked_ids must cover at least 3 different franchises; some selected titles share a franchise.",
            )
    if index.is_empty():
        return []
    return recommend_from_start(
        payload.quiz_answers,
        liked_ids,
        n=payload.limit,
        include_mature=payload.include_mature,
        index=index,
        match_all=payload.match_all,
    )


@router.get("/quiz", response_model=list[dict])
async def get_quiz() -> list[dict]:
    """Returns the recommendation quiz questions."""
    return get_quiz_questions()


@router.post("/recs/quiz", response_model=QuizResponse)
async def post_quiz_recommendations(
    payload: QuizAnswerRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User | None, Depends(get_optional_user)] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> QuizResponse:
    """Computes recommendations from quiz answers.

    If the caller is authenticated, the resulting quiz vector is saved
    to the user's taste_profile as quiz_prior_vec.
    """
    if current_user:
        # Signed-in calls persist the taste profile, so they need CSRF protection.
        verify_csrf(request, x_csrf_token)

    index = get_index()
    if index.is_empty():
        return QuizResponse(results=[], quizVecStored=False)

    include_mature = payload.include_mature
    if current_user and current_user.show_mature:
        include_mature = True

    n = max(1, min(payload.n, settings.REC_MAX_N))
    quiz_vec, _, _ = build_quiz_vector(payload.answers, index)
    results = recommend_from_quiz(
        answers=payload.answers,
        n=n,
        include_mature=include_mature,
        index=index,
        query_vec=quiz_vec,
    )

    stored = False
    if current_user:
        taste_prof = dict(current_user.taste_profile or {})
        taste_prof["quiz_prior_vec"] = [float(x) for x in quiz_vec]
        taste_prof["quiz_answers"] = payload.answers
        current_user.taste_profile = taste_prof
        await db.commit()
        stored = True
        await record_events(
            db, impression_rows(current_user.id, "quiz", (r.id for r in results))
        )

    return QuizResponse(results=results, quizVecStored=stored)


@router.get("/recs/similar/{anime_id}", response_model=list[RecResult])
async def get_similar_anime(
    anime_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    n: Annotated[int, Query(ge=1, le=50)] = settings.REC_DEFAULT_N,
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
    current_user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> list[RecResult]:
    """Recommends anime similar to the specified anime_id.

    - Excludes the seed anime and any same-franchise titles.
    - Logged-out users get pure content similarity + quality re-rank.
    - Logged-in users get a blend of seed similarity and their own taste profile.
    - If seed is mature and include_mature=False, returns 404.
    """
    index = get_index()
    if index.is_empty():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Catalog is empty"
        )

    seed = index.get(anime_id)
    if not seed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime {anime_id} not found in catalog",
        )

    effective_mature = include_mature or (
        bool(current_user.show_mature) if current_user else False
    )

    user_items = None
    quiz_prior = None

    if current_user and current_user.taste_profile:
        tp = current_user.taste_profile
        user_items = tp.get("items", [])
        if "quiz_prior_vec" in tp:
            quiz_prior = np.array(tp["quiz_prior_vec"], dtype=np.float32)

    cache_key = None
    if not user_items and quiz_prior is None:
        cache_key = (get_index_version(), anime_id, n, effective_mature)
        cached = _similar_cache.get(cache_key)
        if cached is not None:
            await _log_similar(db, current_user, anime_id, *cached)
            return cached[0]

    scorer = get_ml_scorer()
    run = partial(
        recommend_similar,
        anime_id=anime_id,
        n=n,
        include_mature=effective_mature,
        user_items=user_items,
        quiz_prior_vec=quiz_prior,
        index=index,
        ml_scorer=scorer,
    )
    try:
        # The scorer makes a blocking HTTP call, so keep it off the event loop.
        results = await run_in_threadpool(run) if scorer else run()
    except MatureSeedError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Anime not found or is restricted content.",
        ) from err

    engine_version = scorer.engine_version() if scorer else settings.REC_ENGINE_VERSION
    if cache_key is not None:
        _similar_cache.set(cache_key, (results, engine_version))
    await _log_similar(db, current_user, anime_id, results, engine_version)
    return results


async def _log_similar(
    db: AsyncSession,
    user: User | None,
    seed_id: int,
    results: list[RecResult],
    engine_version: str,
) -> None:
    if user is not None:
        await record_events(
            db,
            impression_rows(
                user.id,
                "similar",
                (r.id for r in results),
                engine_version=engine_version,
                seed_id=seed_id,
            ),
        )


async def _load_taste_signal(
    db: AsyncSession, user: User, index: VectorIndex
) -> tuple[list[dict[str, Any]], np.ndarray | None]:
    """Return the user's list, feedback and liked titles as engine items, and the quiz prior."""
    # Get user's list entries
    stmt = select(ListEntry).where(ListEntry.user_id == user.id)
    result = await db.execute(stmt)
    list_entries = result.scalars().all()

    # Build user_items from list entries (only completed with rating, and dropped)
    user_items: list[dict[str, Any]] = []
    for entry in list_entries:
        item = {
            "anime_id": entry.anime_id,
            "status": entry.status,
        }
        if entry.rating is not None:
            item["rating"] = entry.rating
        user_items.append(item)

    # Get quiz prior from taste_profile (if any)
    quiz_prior = None
    liked_ids = []
    if user.taste_profile:
        tp = user.taste_profile
        if "quiz_prior_vec" in tp:
            quiz_prior = np.array(tp["quiz_prior_vec"], dtype=np.float32)
        elif tp.get("quiz_answers"):
            quiz_prior, _, _ = build_quiz_vector(tp["quiz_answers"], index)
        liked_ids = tp.get("liked_ids", [])

    listed_ids = {item["anime_id"] for item in user_items}
    hidden_ids = await load_hidden_ids(db, user.id)
    user_items.extend(
        {"anime_id": anime_id, "status": "dropped"}
        for anime_id in hidden_ids
        if anime_id not in listed_ids
    )
    user_items.extend(
        {"anime_id": anime_id, "status": "completed", "rating": 10}
        for anime_id in liked_ids
        if anime_id not in listed_ids and anime_id not in hidden_ids
    )
    liked_franchises = {
        record.franchise_id
        for anime_id in liked_ids
        if (record := index.get(anime_id)) is not None
        and record.franchise_id is not None
    }
    excluded_ids = listed_ids | set(liked_ids)
    user_items.extend(
        {"anime_id": record.id, "status": "planning"}
        for record in index.records
        if record.franchise_id in liked_franchises and record.id not in excluded_ids
    )
    return user_items, quiz_prior


@router.get("/recs/me", response_model=list[RecResult])
async def get_my_recommendations(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    n: Annotated[int, Query(ge=1, le=50)] = settings.REC_DEFAULT_N,
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> list[RecResult]:
    """Personalised recommendations for the authenticated user based on their list.

    Builds recommendations from:
    - Saved taste profile (quiz_answers and liked_ids via the same logic as /api/recs/start)
    - User's ratings on their list (completed with rating)
    - Blended with n/(n+10) weighting, centered on user's own mean
    - Excludes everything already on their list
    - With no profile and no ratings, returns empty list with clear message (no popular fallback)
    """
    index = get_index()
    if index.is_empty():
        return []

    effective_mature = include_mature or current_user.show_mature

    user_items, quiz_prior = await _load_taste_signal(db, current_user, index)

    # If no profile and no ratings, return empty list with message
    has_ratings = any(
        item.get("rating") is not None
        for item in user_items
        if item.get("status") == "completed"
    )
    has_profile = bool(
        current_user.taste_profile
        and (
            current_user.taste_profile.get("quiz_answers")
            or current_user.taste_profile.get("liked_ids")
        )
    )

    if not has_ratings and not has_profile:
        return []

    # Use the engine's recommend_from_profile which already handles:
    # - Rating centering with n/(n+10) weighting
    # - Quiz prior blending
    # - Excluding list entries
    # - Salient feature gate
    scorer = get_ml_scorer()
    run = partial(
        recommend_from_profile,
        user_items=user_items,
        n=n,
        include_mature=effective_mature,
        quiz_prior_vec=quiz_prior,
        index=index,
        ml_ranker=scorer.rank if scorer else None,
    )
    # The ranker makes a blocking HTTP call, so keep it off the event loop.
    results = await run_in_threadpool(run) if scorer else run()
    await record_events(
        db,
        impression_rows(
            current_user.id,
            "for_you",
            (r.id for r in results),
            engine_version=scorer.engine_version() if scorer else None,
        ),
    )
    return results


@router.get("/recs/pick", response_model=RecResult | None)
async def pick_from_planning(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    seen: Annotated[
        list[int] | None,
        Query(
            max_length=200,
            description="Anime IDs already shown, oldest first. Once every title has been shown, picks start over.",
        ),
    ] = None,
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> RecResult | None:
    """Pick one title to watch from the user's planning list, or null if none fits.

    Unreleased titles and titles marked "not interested" are never picked.
    """
    index = get_index()
    if index.is_empty():
        return None

    planned_ids = await db.scalars(
        select(ListEntry.anime_id).where(
            ListEntry.user_id == current_user.id,
            ListEntry.status == "planning",
            ListEntry.anime_id.not_in(
                select(RecFeedback.anime_id).where(
                    RecFeedback.user_id == current_user.id
                )
            ),
        )
    )
    user_items, quiz_prior = await _load_taste_signal(db, current_user, index)
    return pick_planned(
        planned_ids.all(),
        seen or [],
        user_items,
        include_mature or current_user.show_mature,
        quiz_prior,
        index,
    )


@router.get("/recs/feedback", response_model=RecFeedbackResponse)
async def get_rec_feedback(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> RecFeedbackResponse:
    """List the titles the user asked not to see recommended."""
    ids = await load_hidden_ids(db, current_user.id)
    return RecFeedbackResponse(anime_ids=sorted(ids))


@router.put("/recs/feedback/{anime_id}", response_model=RecFeedbackResponse)
async def put_rec_feedback(
    anime_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> RecFeedbackResponse:
    """Mark a title "not interested" so it stops being recommended. Idempotent."""
    record = get_index().get(anime_id)
    if record is None or (record.is_mature and not current_user.show_mature):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Anime not found."
        )
    hidden = await load_hidden_ids(db, current_user.id)
    if anime_id not in hidden:
        db.add(RecFeedback(user_id=current_user.id, anime_id=anime_id))
        await db.commit()
        hidden.add(anime_id)
        await record_events(
            db, [action_row(current_user.id, "not_interested", anime_id)]
        )
    return RecFeedbackResponse(anime_ids=sorted(hidden))


@router.delete("/recs/feedback/{anime_id}", response_model=RecFeedbackResponse)
async def delete_rec_feedback(
    anime_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> RecFeedbackResponse:
    """Undo "not interested" for a title. Idempotent."""
    removed = await db.execute(
        delete(RecFeedback).where(
            RecFeedback.user_id == current_user.id,
            RecFeedback.anime_id == anime_id,
        )
    )
    await db.commit()
    # Read before logging: a failed event write rolls back and expires current_user.
    ids = await load_hidden_ids(db, current_user.id)
    if removed.rowcount:
        await record_events(
            db, [action_row(current_user.id, "undo_not_interested", anime_id)]
        )
    return RecFeedbackResponse(anime_ids=sorted(ids))
