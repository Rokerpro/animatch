"""Authenticated watchlist endpoints with explicit request and response models."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, verify_csrf
from app.db.session import get_db
from app.models.anime import Anime, Genre, anime_genres
from app.models.list_entry import ListEntry
from app.models.user import User
from app.schemas.anime import AnimeCard, PageInfo
from app.schemas.errors import ApiErrorResponse
from app.schemas.list_entries import (
    GenreCount,
    ListAnimeStatus,
    ListDeleteResponse,
    ListEntryPut,
    ListEntryResponse,
    ListResponse,
    ListSort,
    ListStatsResponse,
    ListStatus,
    ListStatusesResponse,
    UpcomingEpisode,
)
from app.schemas.mal_import import (
    MALImportOptions,
    MALImportResponse,
    MALUnmatchedEntry,
    MALUsernameImportRequest,
)
from app.services.airing import MAX_TITLES, next_episodes
from app.services.anilist_list import fetch_anilist_anime_list
from app.services.mal_api import fetch_user_anime_list
from app.services.mal_import import (
    MAX_COMPRESSED_BYTES,
    MAX_XML_BYTES,
    MALAnime,
    build_mal_xml,
    parse_mal_xml,
)
from app.services.maturity import (
    is_mature_anime,
    load_anime_tag_ranks,
    mature_anime_clause,
)
from app.services.rec_events import action_row, record_events
from app.services.title_search import title_filter_clause

router = APIRouter(tags=["list"])

LIST_STATUS_ORDER = ("planning", "watching", "completed", "on_hold", "dropped")

LIST_ERRORS = {
    401: {"model": ApiErrorResponse, "description": "Unauthenticated."},
    403: {"model": ApiErrorResponse, "description": "Missing or invalid CSRF token."},
    404: {"model": ApiErrorResponse, "description": "Requested resource not found."},
    422: {"model": ApiErrorResponse, "description": "Validation error."},
}
IMPORT_ERRORS = {
    **LIST_ERRORS,
    400: {"model": ApiErrorResponse, "description": "Invalid or unsafe XML export."},
    413: {
        "model": ApiErrorResponse,
        "description": "Import exceeds an XML size or entry limit.",
    },
}
READ_ERRORS = {
    401: LIST_ERRORS[401],
    422: LIST_ERRORS[422],
}


def serialize_anime_card(anime: Anime) -> AnimeCard:
    """Serialize catalog fields while retaining the existing camelCase card keys."""
    display_title = (
        anime.title_english
        or anime.title_romaji
        or anime.title_native
        or "Unknown Title"
    )
    return AnimeCard(
        id=anime.id,
        title=display_title,
        title_romaji=anime.title_romaji,
        title_english=anime.title_english,
        title_native=anime.title_native,
        cover_image=anime.cover_image_url,
        cover_color=anime.cover_color,
        banner_image=anime.banner_image_url,
        format=anime.format,
        status=anime.status,
        episodes=anime.episodes,
        duration=anime.duration,
        year=anime.season_year,
        score=anime.average_score,
        popularity=anime.popularity,
        is_adult=anime.is_adult,
        genres=[genre.name for genre in anime.genres],
    )


def serialize_list_entry(entry: ListEntry) -> ListEntryResponse:
    """Serialize a list row for the list API."""
    return ListEntryResponse(
        id=entry.id,
        anime_id=entry.anime_id,
        anime=serialize_anime_card(entry.anime),
        status=entry.status,
        rating=entry.rating,
        progress=entry.progress,
        source=entry.source,
        added_at=entry.added_at,
        updated_at=entry.updated_at,
    )


@router.get(
    "/list",
    response_model=ListResponse,
    responses=READ_ERRORS,
    description=(
        "Returns the authenticated user's list. `includeMature` controls filtering "
        "directly and does not use the account's `show_mature` setting. Entry fields "
        "remain snake_case; nested anime card fields are camelCase."
    ),
)
async def get_list(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    q: Annotated[
        str | None,
        Query(max_length=200, description="Search across title fields and synonyms"),
    ] = None,
    status_filter: Annotated[
        ListStatus | None,
        Query(alias="status", description="Filter by watchlist status."),
    ] = None,
    sort: Annotated[
        ListSort, Query(description="Sort by updated time, rating, or title.")
    ] = ListSort.UPDATED,
    page: Annotated[int, Query(ge=1, description="Page number.")] = 1,
    page_size: Annotated[
        int,
        Query(ge=1, le=50, alias="pageSize", description="Items per page (max 50)."),
    ] = 24,
    include_mature: Annotated[
        bool,
        Query(
            alias="includeMature",
            description="Include adult content; defaults to false, independent of account setting.",
        ),
    ] = False,
) -> ListResponse:
    """Return an accurately counted, paginated list for the authenticated user."""
    query = (
        select(ListEntry)
        .join(ListEntry.anime)
        .where(ListEntry.user_id == current_user.id)
        .options(selectinload(ListEntry.anime).selectinload(Anime.genres))
    )
    if status_filter is not None:
        query = query.where(ListEntry.status == status_filter.value)
    title_clause = title_filter_clause(q, db.get_bind().dialect.name)
    if title_clause is not None:
        query = query.where(title_clause)
    if not include_mature:
        query = query.where(~mature_anime_clause())

    count_stmt = select(func.count()).select_from(query.order_by(None).subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    if sort is ListSort.RATING:
        query = query.order_by(
            ListEntry.rating.desc().nulls_last(), ListEntry.updated_at.desc()
        )
    elif sort is ListSort.TITLE:
        query = query.order_by(
            func.coalesce(
                Anime.title_english, Anime.title_romaji, Anime.title_native
            ).asc()
        )
    else:
        query = query.order_by(ListEntry.updated_at.desc())

    entries = (
        (await db.execute(query.offset((page - 1) * page_size).limit(page_size)))
        .scalars()
        .all()
    )
    last_page = max(1, math.ceil(total / page_size))
    return ListResponse(
        items=[serialize_list_entry(entry) for entry in entries],
        page_info=PageInfo(
            total=total,
            current_page=page,
            last_page=last_page,
            per_page=page_size,
            has_next_page=page < last_page,
        ),
    )


@router.get(
    "/list/upcoming",
    response_model=list[UpcomingEpisode],
    responses=READ_ERRORS,
    description=(
        "Next episodes of the titles the user is watching, soonest first. Empty when "
        "nothing is scheduled or AniList cannot be reached."
    ),
)
async def get_upcoming_episodes(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> list[UpcomingEpisode]:
    """Look up schedules for the most recently updated unfinished titles."""
    query = (
        select(ListEntry.anime_id)
        .join(ListEntry.anime)
        .where(
            ListEntry.user_id == current_user.id,
            ListEntry.status == ListStatus.WATCHING.value,
            # The catalog may not know yet that a title started, but never
            # lists one as finished too early.
            Anime.status.in_(("RELEASING", "NOT_YET_RELEASED")),
        )
        .order_by(ListEntry.updated_at.desc())
        .limit(MAX_TITLES)
    )
    if not include_mature:
        query = query.where(~mature_anime_clause())
    upcoming = await next_episodes(list((await db.scalars(query)).all()))
    return [
        UpcomingEpisode(
            anime_id=anime_id,
            episode=episode,
            airing_at=datetime.fromtimestamp(airing_at, UTC),
        )
        for anime_id, (episode, airing_at) in sorted(
            upcoming.items(), key=lambda item: item[1][1]
        )
    ]


@router.get(
    "/list/stats",
    response_model=ListStatsResponse,
    responses=READ_ERRORS,
    description="Summary counts, rating distribution, and top genres for the user's list.",
)
async def get_list_stats(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> ListStatsResponse:
    """Aggregate the authenticated user's list in the database."""
    base = (
        select(ListEntry.id)
        .join(ListEntry.anime)
        .where(ListEntry.user_id == current_user.id)
    )
    if not include_mature:
        base = base.where(~mature_anime_clause())
    ids = base.subquery()

    status_rows = await db.execute(
        select(ListEntry.status, func.count())
        .where(ListEntry.id.in_(select(ids.c.id)))
        .group_by(ListEntry.status)
    )
    by_status = {name: 0 for name in LIST_STATUS_ORDER}
    by_status.update({name: count for name, count in status_rows.all()})

    rating_rows = await db.execute(
        select(ListEntry.rating, func.count())
        .where(ListEntry.id.in_(select(ids.c.id)), ListEntry.rating.is_not(None))
        .group_by(ListEntry.rating)
    )
    distribution = {str(score): 0 for score in range(1, 11)}
    rated = 0
    weighted = 0
    for score, count in rating_rows.all():
        distribution[str(score)] = count
        rated += count
        weighted += score * count

    genre_rows = await db.execute(
        select(Genre.name, func.count().label("n"))
        .join(anime_genres, anime_genres.c.genre_id == Genre.id)
        .join(ListEntry, ListEntry.anime_id == anime_genres.c.anime_id)
        .where(ListEntry.id.in_(select(ids.c.id)))
        .group_by(Genre.name)
        .order_by(func.count().desc(), Genre.name)
        .limit(5)
    )
    return ListStatsResponse(
        total=sum(by_status.values()),
        by_status=by_status,
        rated_count=rated,
        mean_rating=round(weighted / rated, 2) if rated else None,
        rating_distribution=distribution,
        top_genres=[GenreCount(genre=g, count=n) for g, n in genre_rows.all()],
    )


@router.get(
    "/list/export",
    responses={**READ_ERRORS, 200: {"description": "JSON or MAL XML download."}},
    description=(
        "Download the user's list. `format=json` (default) or `format=xml` for a "
        "MyAnimeList-compatible file that this site's importer also accepts."
    ),
)
async def export_list(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    export_format: Annotated[
        str, Query(alias="format", pattern="^(json|xml)$")
    ] = "json",
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> Response:
    """Export the authenticated user's list, hiding mature titles by default."""
    query = (
        select(ListEntry)
        .join(ListEntry.anime)
        .where(ListEntry.user_id == current_user.id)
        .order_by(ListEntry.added_at, ListEntry.id)
    )
    if not include_mature:
        query = query.where(~mature_anime_clause())
    entries = (await db.execute(query)).scalars().all()
    headers = {"Cache-Control": "no-store"}

    def title_of(entry: ListEntry) -> str:
        anime = entry.anime
        return anime.title_english or anime.title_romaji or anime.title_native or ""

    if export_format == "xml":
        rows = [
            (
                entry.anime.id_mal,
                title_of(entry),
                entry.status,
                entry.rating,
                entry.progress,
            )
            for entry in entries
            if entry.anime.id_mal
        ]
        headers["Content-Disposition"] = 'attachment; filename="animatch-list.xml"'
        return Response(
            build_mal_xml(rows), media_type="application/xml", headers=headers
        )

    headers["Content-Disposition"] = 'attachment; filename="animatch-list.json"'
    return JSONResponse(
        [
            {
                "anime_id": entry.anime_id,
                "mal_id": entry.anime.id_mal,
                "title": title_of(entry),
                "status": entry.status,
                "rating": entry.rating,
                "progress": entry.progress,
                "added_at": entry.added_at.isoformat(),
                "updated_at": entry.updated_at.isoformat(),
            }
            for entry in entries
        ],
        headers=headers,
    )


@router.get(
    "/list/statuses",
    response_model=ListStatusesResponse,
    responses=READ_ERRORS,
    description=(
        "Returns only the authenticated user's matching list entries. Unknown anime "
        "IDs and IDs absent from the caller's list are omitted. `includeMature` "
        "controls filtering directly, matching GET /api/list."
    ),
)
async def get_list_statuses(
    ids: Annotated[
        str,
        Query(
            description="Comma-separated anime IDs (1–50). Empty or non-integer values are rejected."
        ),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    include_mature: Annotated[
        bool,
        Query(
            alias="includeMature",
            description="Include adult content; defaults to false, independent of account setting.",
        ),
    ] = False,
) -> ListStatusesResponse:
    """Return this user's list state for up to 50 anime IDs in one query."""
    raw_ids = ids.split(",")
    if not ids.strip() or len(raw_ids) > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="ids must contain between 1 and 50 comma-separated integer IDs",
        )
    try:
        anime_ids = [int(value.strip()) for value in raw_ids]
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="ids must contain only comma-separated integers",
        ) from err

    query = (
        select(ListEntry)
        .join(ListEntry.anime)
        .where(
            ListEntry.user_id == current_user.id,
            ListEntry.anime_id.in_(anime_ids),
        )
    )
    if not include_mature:
        query = query.where(~mature_anime_clause())
    entries = (await db.execute(query)).scalars().all()
    return ListStatusesResponse(
        items=[
            ListAnimeStatus(
                anime_id=entry.anime_id,
                status=entry.status,
                rating=entry.rating,
            )
            for entry in entries
        ]
    )


async def _import_mal_entries(
    db: AsyncSession,
    user: User,
    total_entries: int,
    parsed_entries: list[MALAnime],
    dry_run: bool,
) -> MALImportResponse:
    """Match entries by MAL ID, or AniList entries by catalog ID, and add the new ones."""
    mal_ids = [e.mal_id for e in parsed_entries if e.mal_id is not None]
    anime_ids = [e.anime_id for e in parsed_entries if e.anime_id is not None]
    catalog_result = await db.execute(
        select(Anime)
        .where(or_(Anime.id_mal.in_(mal_ids), Anime.id.in_(anime_ids)))
        .order_by(Anime.id)
    )
    catalog_by_id: dict[int, Anime] = {}
    catalog_by_mal_id: dict[int, Anime] = {}
    for anime in catalog_result.scalars().all():
        catalog_by_id[anime.id] = anime
        if anime.id_mal is not None:
            catalog_by_mal_id.setdefault(anime.id_mal, anime)

    matches = [
        (
            item,
            catalog_by_id.get(item.anime_id) or catalog_by_mal_id.get(item.mal_id),
        )
        for item in parsed_entries
    ]
    existing_result = await db.execute(
        select(ListEntry.anime_id).where(
            ListEntry.user_id == user.id,
            ListEntry.anime_id.in_([anime.id for _, anime in matches if anime]),
        )
    )
    existing_ids = set(existing_result.scalars().all())

    to_create: list[ListEntry] = []
    unmatched: list[MALUnmatchedEntry] = []
    skipped_existing = 0
    for item, anime in matches:
        if anime is None:
            unmatched.append(MALUnmatchedEntry(title=item.title, mal_id=item.mal_id))
        elif anime.id in existing_ids:
            skipped_existing += 1
        else:
            to_create.append(
                ListEntry(
                    user_id=user.id,
                    anime_id=anime.id,
                    status=item.status,
                    rating=item.rating,
                    # Same cap and completed rule the list PUT applies.
                    progress=(
                        item.progress
                        if anime.episodes is None
                        else (
                            anime.episodes
                            if item.status == "completed"
                            else min(item.progress, anime.episodes)
                        )
                    ),
                    source=(
                        "mal_import" if item.anime_id is None else "anilist_import"
                    ),
                )
            )

    if not dry_run and to_create:
        db.add_all(to_create)
        await db.commit()

    return MALImportResponse(
        total_entries=total_entries,
        to_import=len(to_create),
        skipped_existing=skipped_existing,
        unmatched_count=len(unmatched),
        unmatched=unmatched[:50],
    )


@router.post(
    "/list/import",
    response_model=MALImportResponse,
    status_code=status.HTTP_200_OK,
    responses=IMPORT_ERRORS,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                        "description": (
                            "Raw MyAnimeList XML bytes. Gzip-compressed XML is "
                            "detected by its magic bytes."
                        ),
                    }
                }
            },
        }
    },
    description=(
        "Imports a plain MyAnimeList XML export or gzip-compressed XML into the "
        "authenticated user's list. Catalog matching uses MAL IDs only. Existing "
        "entries are skipped, imported entries are marked with source `mal_import`, "
        "and `dry_run=true` reports the same summary without writing. The request "
        "body is raw XML bytes; multipart uploads are not supported."
    ),
)
async def import_mal_list(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    _: Annotated[None, Depends(verify_csrf)],
    options: Annotated[MALImportOptions, Query()],
) -> MALImportResponse:
    """Import new entries from an XML export using only catalog MAL IDs."""
    body = bytearray()
    upload_limit = MAX_XML_BYTES
    async for chunk in request.stream():
        prefix = bytes(body[:2]) + chunk[: max(0, 2 - len(body))]
        if len(prefix) == 2 and prefix == b"\x1f\x8b":
            upload_limit = MAX_COMPRESSED_BYTES
        if len(body) + len(chunk) > upload_limit:
            limit_text = (
                "5 MB compressed" if upload_limit == MAX_COMPRESSED_BYTES else "25 MB"
            )
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Request body exceeds the {limit_text} upload limit.",
            )
        body.extend(chunk)

    total_entries, parsed_entries = parse_mal_xml(bytes(body))
    return await _import_mal_entries(
        db, current_user, total_entries, parsed_entries, options.dry_run
    )


@router.post(
    "/list/import/username",
    response_model=MALImportResponse,
    status_code=status.HTTP_200_OK,
    responses={
        **LIST_ERRORS,
        400: {
            "model": ApiErrorResponse,
            "description": "The list is private or empty.",
        },
        404: {"model": ApiErrorResponse, "description": "Unknown username."},
        413: IMPORT_ERRORS[413],
        502: {
            "model": ApiErrorResponse,
            "description": "MyAnimeList or AniList failed.",
        },
        503: {
            "model": ApiErrorResponse,
            "description": "No MAL client ID is configured, or AniList is busy.",
        },
    },
    description=(
        "Imports a public MyAnimeList or AniList anime list by username. Skipping "
        "and `dry_run` behave exactly like the XML import. MyAnimeList entries match "
        "by MAL ID; AniList entries match by catalog ID and are marked with source "
        "`anilist_import`."
    ),
)
async def import_mal_username(
    payload: MALUsernameImportRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    _: Annotated[None, Depends(verify_csrf)],
    options: Annotated[MALImportOptions, Query()],
) -> MALImportResponse:
    """Import new entries from a public MyAnimeList or AniList list."""
    fetch = (
        fetch_anilist_anime_list
        if payload.service == "anilist"
        else fetch_user_anime_list
    )
    total_entries, parsed_entries = await fetch(payload.username)
    return await _import_mal_entries(
        db, current_user, total_entries, parsed_entries, options.dry_run
    )


@router.put(
    "/list/{anime_id}",
    status_code=status.HTTP_200_OK,
    response_model=ListEntryResponse,
    responses=LIST_ERRORS,
    description=(
        "Create or partially update the caller's list entry. Omitted fields retain "
        "their existing values; an explicit `rating: null` clears the rating. A "
        "rating-only request for a missing entry creates it with status `planning`. "
        "Mature anime are allowed only when the account's `show_mature` setting is "
        "true; this operation has no `includeMature` query parameter. Entry fields "
        "remain snake_case and nested anime card fields are camelCase."
    ),
)
async def put_list_entry(
    anime_id: int,
    payload: ListEntryPut,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    _: Annotated[None, Depends(verify_csrf)],
) -> ListEntryResponse:
    """Create or update a list entry while preserving documented partial semantics."""
    stmt = (
        select(Anime)
        .where(Anime.id == anime_id)
        .options(selectinload(Anime.genres), selectinload(Anime.tags))
    )
    anime = (await db.execute(stmt)).scalar_one_or_none()
    if not anime:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime with id {anime_id} not found",
        )
    tag_ranks = await load_anime_tag_ranks(db, anime)
    if not current_user.show_mature and is_mature_anime(anime, tag_ranks):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime with id {anime_id} not found",
        )

    provided = payload.model_fields_set
    if (
        "progress" in provided
        and anime.episodes is not None
        and payload.progress > anime.episodes
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"progress cannot exceed {anime.episodes} episodes",
        )
    new_status = payload.status if "status" in provided else None
    new_rating = payload.rating if "rating" in provided else None
    result = await db.execute(
        select(ListEntry).where(
            ListEntry.user_id == current_user.id,
            ListEntry.anime_id == anime_id,
        )
    )
    entry = result.scalar_one_or_none()
    events: list[dict] = []
    if entry is None:
        events.append(
            action_row(
                current_user.id,
                "add_to_list",
                anime_id,
                new_status.value if new_status is not None else "planning",
            )
        )
        if new_rating is not None:
            events.append(action_row(current_user.id, "rate", anime_id, new_rating))
        if "progress" in provided and payload.progress:
            events.append(
                action_row(current_user.id, "progress", anime_id, payload.progress)
            )
        entry = ListEntry(
            user_id=current_user.id,
            anime_id=anime_id,
            status=(new_status.value if new_status is not None else "planning"),
            rating=new_rating,
            progress=payload.progress if "progress" in provided else 0,
            source="manual",
        )
        db.add(entry)
    else:
        if new_status is not None and new_status.value != entry.status:
            events.append(
                action_row(current_user.id, "status_change", anime_id, new_status.value)
            )
        if "rating" in provided and new_rating != entry.rating:
            events.append(action_row(current_user.id, "rate", anime_id, new_rating))
        if "progress" in provided and payload.progress != entry.progress:
            events.append(
                action_row(current_user.id, "progress", anime_id, payload.progress)
            )
        if new_status is not None:
            entry.status = new_status.value
        if "rating" in provided:
            entry.rating = new_rating
        if "progress" in provided:
            entry.progress = payload.progress

    # Completing a title means every episode is watched.
    if (
        new_status is not None
        and new_status.value == "completed"
        and "progress" not in provided
        and anime.episodes is not None
    ):
        entry.progress = anime.episodes

    await db.commit()
    await db.refresh(entry)
    await db.refresh(entry, attribute_names=["anime"])
    response = serialize_list_entry(entry)
    await record_events(db, events)
    return response


@router.delete(
    "/list/{anime_id}",
    status_code=status.HTTP_200_OK,
    response_model=ListDeleteResponse,
    responses=LIST_ERRORS,
    description=(
        "Delete one of the caller's entries. No maturity check is performed on "
        "purpose: users can always remove anything from their own list, including "
        "entries hidden by mature-content settings."
    ),
)
async def delete_list_entry(
    anime_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    _: Annotated[None, Depends(verify_csrf)],
) -> ListDeleteResponse:
    """Delete a list entry, even if its anime is currently hidden as mature."""
    result = await db.execute(
        select(ListEntry).where(
            ListEntry.user_id == current_user.id,
            ListEntry.anime_id == anime_id,
        )
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"List entry for anime {anime_id} not found",
        )
    await db.delete(entry)
    await db.commit()
    await record_events(db, [action_row(current_user.id, "remove_from_list", anime_id)])
    return ListDeleteResponse(message=f"List entry for anime {anime_id} deleted")
