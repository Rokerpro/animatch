"""Shareable taste cards and compatibility results. No account needed."""

from __future__ import annotations

import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.throttle import throttle
from app.db.session import get_db
from app.models.taste_card import TasteCard
from app.recs.engine import get_index
from app.recs.vectors import VectorIndex
from app.schemas.mal_import import ListService
from app.schemas.taste_card import (
    CardRequest,
    CompatData,
    CompatRequest,
    SavedCardResponse,
    TasteCardData,
)
from app.services.anilist_list import fetch_anilist_anime_list
from app.services.card_image import render_card
from app.services.mal_api import fetch_user_anime_list
from app.services.mal_import import MALAnime
from app.services.taste_card import (
    MIN_RATED,
    NotEnoughRatings,
    adult_tag_names,
    build_card,
    build_compat,
    match_list,
)

router = APIRouter(tags=["cards"])

FRESH_FOR = timedelta(hours=24)
# Cards name real people: crawlers may read them for link previews, not list them.
NOINDEX = {"X-Robots-Tag": "noindex"}
SITE_NAMES: dict[ListService, str] = {"mal": "MyAnimeList", "anilist": "AniList"}
create_limit = Depends(throttle("cards", "RATE_LIMIT_CARDS_PER_MINUTE"))
read_limit = Depends(throttle("catalog", "RATE_LIMIT_CATALOG_PER_MINUTE"))


def _response(row: TasteCard) -> SavedCardResponse:
    return SavedCardResponse.model_validate(
        {
            "slug": row.slug,
            "kind": row.kind,
            "created_at": row.created_at,
            row.kind: row.payload,
        }
    )


def _data(row: TasteCard) -> TasteCardData | CompatData:
    model = TasteCardData if row.kind == "card" else CompatData
    return model.model_validate(row.payload)


def _subject(username: str, service: ListService) -> str:
    """MAL names stay bare so links made before AniList support keep their row."""
    name = username.lower()
    return f"anilist:{name}" if service == "anilist" else name


async def _fetch_list(username: str, service: ListService) -> list[MALAnime]:
    fetch = fetch_anilist_anime_list if service == "anilist" else fetch_user_anime_list
    _, entries = await fetch(username)
    return entries


async def _find(db: AsyncSession, kind: str, subject: str) -> TasteCard | None:
    return await db.scalar(
        select(TasteCard).where(TasteCard.kind == kind, TasteCard.subject == subject)
    )


def _is_fresh(row: TasteCard) -> bool:
    created = row.created_at
    if created.tzinfo is None:  # SQLite drops the timezone
        created = created.replace(tzinfo=UTC)
    return datetime.now(UTC) - created < FRESH_FOR


async def _save(
    db: AsyncSession, kind: str, subject: str, data: BaseModel
) -> TasteCard:
    """Insert or refresh the one row per subject, so shared links keep working."""
    payload, now = data.model_dump(mode="json"), datetime.now(UTC)
    row = await _find(db, kind, subject)
    if row is None:
        row = TasteCard(
            slug=secrets.token_urlsafe(8),
            kind=kind,
            subject=subject,
            payload=payload,
            created_at=now,
        )
        db.add(row)
    else:
        row.payload, row.created_at = payload, now
    try:
        await db.commit()
    except IntegrityError:
        # Another request saved the same subject first; theirs is just as new.
        await db.rollback()
        row = await _find(db, kind, subject)
        if row is None:
            raise
    return row


def _ready_index() -> VectorIndex:
    index = get_index()
    if index.is_empty():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The catalog is still loading. Try again in a moment.",
        )
    return index


def _not_enough(err: NotEnoughRatings) -> HTTPException:
    return HTTPException(
        status.HTTP_400_BAD_REQUEST,
        f"{err.username} needs at least {MIN_RATED} completed anime with different "
        f"scores on {SITE_NAMES[err.service]}.",
    )


@router.post("/cards", response_model=SavedCardResponse, dependencies=[create_limit])
async def create_card(
    payload: CardRequest, db: Annotated[AsyncSession, Depends(get_db)]
) -> SavedCardResponse:
    """Build a taste card from a public list, or return one from the last day."""
    username, service = payload.username, payload.service
    subject = _subject(username, service)
    row = await _find(db, "card", subject)
    if row is None or not _is_fresh(row):
        index = _ready_index()
        entries = await _fetch_list(username, service)
        items = await match_list(db, entries, index)
        try:
            card = await build_card(
                username, items, index, await adult_tag_names(db), service
            )
        except NotEnoughRatings as err:
            raise _not_enough(err) from err
        row = await _save(db, "card", subject, card)
    return _response(row)


@router.post("/compat", response_model=SavedCardResponse, dependencies=[create_limit])
async def create_compat(
    payload: CompatRequest, db: Annotated[AsyncSession, Depends(get_db)]
) -> SavedCardResponse:
    """Compare two public lists, or return a comparison from the last day."""
    (a, service_a), (b, service_b) = sorted(
        ((payload.a, payload.a_service), (payload.b, payload.b_service)),
        key=lambda person: _subject(*person),
    )
    subject = f"{_subject(a, service_a)}|{_subject(b, service_b)}"
    row = await _find(db, "compat", subject)
    if row is None or not _is_fresh(row):
        index = _ready_index()
        list_a, list_b = await asyncio.gather(
            _fetch_list(a, service_a), _fetch_list(b, service_b)
        )
        items_a = await match_list(db, list_a, index)
        items_b = await match_list(db, list_b, index)
        try:
            compat = build_compat(a, b, items_a, items_b, index, service_a, service_b)
        except NotEnoughRatings as err:
            raise _not_enough(err) from err
        row = await _save(db, "compat", subject, compat)
    return _response(row)


async def saved_card(
    slug: str, db: Annotated[AsyncSession, Depends(get_db)]
) -> TasteCard:
    row = await db.scalar(select(TasteCard).where(TasteCard.slug == slug))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This card does not exist.")
    return row


SavedCard = Annotated[TasteCard, Depends(saved_card)]


@router.get(
    "/cards/{slug}", response_model=SavedCardResponse, dependencies=[read_limit]
)
async def get_card(row: SavedCard, response: Response) -> SavedCardResponse:
    """A saved taste card or comparison."""
    response.headers.update(NOINDEX)
    return _response(row)


@router.delete(
    "/cards/{slug}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[create_limit],
)
async def delete_card(
    row: SavedCard, db: Annotated[AsyncSession, Depends(get_db)]
) -> None:
    """Remove a card. Cards have no owner, so whoever has the link may do this:
    the person it describes is often not the one who made it."""
    await db.delete(row)
    await db.commit()


# No .png in the path: nginx serves *.png from the static files, even under /api.
@router.get("/cards/{slug}/image", response_class=Response, dependencies=[read_limit])
async def get_card_image(row: SavedCard) -> Response:
    """The preview image as a PNG."""
    png = await run_in_threadpool(render_card, _data(row))
    return Response(
        png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600", **NOINDEX},
    )


@router.get(
    "/cards/{slug}/share", response_class=HTMLResponse, dependencies=[read_limit]
)
async def share_card(row: SavedCard) -> HTMLResponse:
    """The link people share: preview tags for crawlers, then on to the real page."""
    data = _data(row)
    if isinstance(data, TasteCardData):
        title, text = f"{data.username} is {data.archetype}", data.roast
        path = f"/card/{row.slug}"
    else:
        title = f"{data.username_a} and {data.username_b}: {data.match}% match"
        text, path = data.summary, f"/match/{row.slug}"
    site = settings.FRONTEND_URL.rstrip("/")
    image = f"{site}/api/cards/{row.slug}/image"
    title, text, url = escape(title), escape(text), escape(site + path)
    return HTMLResponse(
        headers=NOINDEX,
        content=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="description" content="{text}">
<meta property="og:site_name" content="AniMatch">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{text}">
<meta property="og:image" content="{escape(image)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta http-equiv="refresh" content="0;url={url}">
</head><body><a href="{url}">Open the card</a></body></html>""",
    )
