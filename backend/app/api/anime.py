"""Anime catalog endpoints: search, filter, detail, genres, tags."""

import math
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_optional_user
from app.core.config import settings
from app.core.text import normalize_title_search
from app.core.throttle import throttle
from app.db.session import get_db
from app.models.anime import Anime, Genre, Tag, anime_genres, anime_tags
from app.models.user import User
from app.schemas.anime import (
    AnimeCard,
    AnimeDetail,
    AnimeListResponse,
    ExtraItem,
    FiltersResponse,
    MainStoryItem,
    PageInfo,
    SeasonItem,
    SeasonsResponse,
    StreamingLink,
    TagDetail,
)
from app.services.maturity import (
    MATURE_GENRES,
    is_mature_anime,
    load_anime_tag_ranks,
    mature_anime_clause,
)
from app.services.rec_events import action_row, record_events
from app.services.seasons import load_seasons
from app.services.title_search import normalized_title_column, title_filter_clause

router = APIRouter(
    tags=["anime"],
    dependencies=[Depends(throttle("catalog", "RATE_LIMIT_CATALOG_PER_MINUTE"))],
)

ALLOWED_SORTS = {"popularity", "score", "year", "title"}

# Public pages for search engines. Taste cards and matches name real people, so
# only the forms that make them belong here, never a result.
SITEMAP_PAGES = ("/", "/browse", "/quiz", "/card", "/match", "/privacy")


def parse_comma_list(values: list[str] | None) -> list[str]:
    """Flattens list of strings that may contain comma-separated entries."""
    if not values:
        return []
    result = []
    for val in values:
        for part in val.split(","):
            cleaned = part.strip()
            if cleaned:
                result.append(cleaned)
    return result


def serialize_anime_card(anime: Anime) -> AnimeCard:
    """Serializes an Anime ORM model into AnimeCard schema."""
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
        genres=[g.name for g in anime.genres],
    )


def serialize_anime_detail(
    anime: Anime, tag_details: list[TagDetail] | None = None
) -> AnimeDetail:
    """Serializes an Anime ORM model into full AnimeDetail schema."""
    card = serialize_anime_card(anime)
    tags_list = (
        [td.name for td in tag_details]
        if tag_details is not None
        else [t.name for t in anime.tags]
    )
    return AnimeDetail(
        **card.model_dump(),
        synopsis=anime.description,
        season=anime.season,
        season_year=anime.season_year,
        studio=anime.main_studio,
        source=anime.source,
        id_mal=anime.id_mal,
        synonyms=anime.synonyms or [],
        tags=tags_list,
        tag_details=tag_details or [],
        streaming_links=[StreamingLink(**link) for link in anime.streaming_links],
        trailer_url=anime.trailer_url,
    )


@router.get("/anime", response_model=AnimeListResponse)
async def list_anime(
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[
        str | None,
        Query(max_length=200, description="Search across title fields and synonyms"),
    ] = None,
    genres: Annotated[
        list[str] | None, Query(description="Must match all selected genres")
    ] = None,
    exclude_genres: Annotated[
        list[str] | None,
        Query(alias="excludeGenres", description="Must exclude these genres"),
    ] = None,
    tags: Annotated[
        list[str] | None, Query(description="Must match all selected tags")
    ] = None,
    format: Annotated[
        str | None, Query(description="Format e.g. TV, MOVIE, OVA")
    ] = None,
    year_min: Annotated[
        int | None, Query(alias="yearMin", description="Minimum release year")
    ] = None,
    year_max: Annotated[
        int | None, Query(alias="yearMax", description="Maximum release year")
    ] = None,
    min_score: Annotated[
        int | None, Query(alias="minScore", description="Minimum average score 0-100")
    ] = None,
    max_episodes: Annotated[
        int | None, Query(alias="maxEpisodes", description="Maximum episode count")
    ] = None,
    status: Annotated[
        str | None, Query(description="Status e.g. FINISHED, RELEASING")
    ] = None,
    sort: Annotated[
        str, Query(description="Sort by: popularity, score, year, title")
    ] = "popularity",
    page: Annotated[int, Query(ge=1, description="Page number")] = 1,
    page_size: Annotated[
        int, Query(ge=1, le=50, alias="pageSize", description="Items per page (max 50)")
    ] = 24,
    per_page: Annotated[
        int | None, Query(ge=1, le=50, alias="perPage", include_in_schema=False)
    ] = None,
    include_mature: Annotated[
        bool, Query(alias="includeMature", description="Include adult content")
    ] = False,
) -> AnimeListResponse:
    """Browse catalog with filters, FTS search, and pagination."""
    effective_page_size = per_page if per_page is not None else page_size
    sort_key = sort.lower().strip()
    if sort_key not in ALLOWED_SORTS:
        sort_key = "popularity"

    query = select(Anime)

    # 1. Title search
    clean_q = normalize_title_search(q)
    title_clause = title_filter_clause(q, db.get_bind().dialect.name)
    if title_clause is not None:
        query = query.where(title_clause)

    # 2. Mature content server-side exclusion
    if not include_mature:
        query = query.where(~mature_anime_clause())

    # 3. Genre filters (EXISTS: all selected genres must match)
    parsed_genres = parse_comma_list(genres)
    for gname in parsed_genres:
        has_genre = exists(
            select(1)
            .select_from(anime_genres)
            .join(Genre, anime_genres.c.genre_id == Genre.id)
            .where(
                anime_genres.c.anime_id == Anime.id,
                func.lower(Genre.name) == gname.lower(),
            )
        )
        query = query.where(has_genre)

    # 4. Exclude genres filter (~EXISTS: excluded genres must not match)
    parsed_exclude = parse_comma_list(exclude_genres)
    if parsed_exclude:
        has_excluded_genre = exists(
            select(1)
            .select_from(anime_genres)
            .join(Genre, anime_genres.c.genre_id == Genre.id)
            .where(
                anime_genres.c.anime_id == Anime.id,
                func.lower(Genre.name).in_([eg.lower() for eg in parsed_exclude]),
            )
        )
        query = query.where(~has_excluded_genre)

    # 5. Tag filters (EXISTS: all selected tags must match)
    parsed_tags = parse_comma_list(tags)
    for tname in parsed_tags:
        has_tag = exists(
            select(1)
            .select_from(anime_tags)
            .join(Tag, anime_tags.c.tag_id == Tag.id)
            .where(
                anime_tags.c.anime_id == Anime.id,
                func.lower(Tag.name) == tname.lower(),
            )
        )
        query = query.where(has_tag)

    # 6. Metadata filters
    if format:
        query = query.where(func.upper(Anime.format) == format.strip().upper())
    if year_min is not None:
        query = query.where(Anime.season_year >= year_min)
    if year_max is not None:
        query = query.where(Anime.season_year <= year_max)
    if min_score is not None:
        query = query.where(Anime.average_score >= min_score)
    if max_episodes is not None:
        query = query.where(Anime.episodes <= max_episodes)
    if status:
        query = query.where(func.upper(Anime.status) == status.strip().upper())

    # 7. Total count query
    count_stmt = select(func.count()).select_from(query.order_by(None).subquery())
    total_res = await db.execute(count_stmt)
    total = total_res.scalar() or 0

    # 8. Sorting & Ordering
    order_criteria = []

    # Exact title match boost if search term given
    if clean_q:
        exact_english = func.lower(normalized_title_column(Anime.title_english))
        exact_romaji = func.lower(normalized_title_column(Anime.title_romaji))
        exact_native = func.lower(normalized_title_column(Anime.title_native))
        exact_match_score = case(
            (exact_romaji == clean_q, 1),
            (exact_english == clean_q, 1),
            (exact_native == clean_q, 1),
            else_=0,
        )
        order_criteria.append(exact_match_score.desc())

    if sort_key == "score":
        order_criteria.append(Anime.average_score.desc().nulls_last())
    elif sort_key == "year":
        order_criteria.append(Anime.season_year.desc().nulls_last())
    elif sort_key == "title":
        order_criteria.append(
            func.coalesce(
                Anime.title_english, Anime.title_romaji, Anime.title_native
            ).asc()
        )
    else:  # popularity
        order_criteria.append(Anime.popularity.desc())

    # Tiebreaker
    order_criteria.append(Anime.id.asc())
    query = query.order_by(*order_criteria)

    # 9. Pagination
    offset = (page - 1) * effective_page_size
    query = (
        query.offset(offset)
        .limit(effective_page_size)
        .options(selectinload(Anime.genres), selectinload(Anime.tags))
    )

    result = await db.execute(query)
    items = result.scalars().all()

    last_page = max(1, math.ceil(total / effective_page_size)) if total > 0 else 1
    has_next_page = page < last_page

    return AnimeListResponse(
        items=[serialize_anime_card(item) for item in items],
        page_info=PageInfo(
            total=total,
            current_page=page,
            last_page=last_page,
            per_page=effective_page_size,
            has_next_page=has_next_page,
        ),
    )


@router.get("/anime/filters", response_model=FiltersResponse)
async def get_filters(
    db: Annotated[AsyncSession, Depends(get_db)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> FiltersResponse:
    """Returns available genres and tags for filter controls."""
    # Genres
    genre_stmt = select(Genre.name).order_by(Genre.name.asc())
    if not include_mature:
        genre_stmt = genre_stmt.where(~func.lower(Genre.name).in_(list(MATURE_GENRES)))
    genre_res = await db.execute(genre_stmt)
    genres = list(genre_res.scalars().all())

    # Tags
    tag_stmt = select(Tag.name).order_by(Tag.name.asc())
    if not include_mature:
        tag_stmt = tag_stmt.where(Tag.is_adult.is_(False))
    tag_res = await db.execute(tag_stmt)
    tags = list(tag_res.scalars().all())

    return FiltersResponse(genres=genres, tags=tags)


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(db: Annotated[AsyncSession, Depends(get_db)]) -> Response:
    """Public pages and every non-mature title page; the site serves it at /sitemap.xml."""
    # shortcut: one file holds 50,000 URLs, split it if the catalog gets near that.
    ids = await db.scalars(
        select(Anime.id).where(~mature_anime_clause()).order_by(Anime.id)
    )
    site = settings.FRONTEND_URL.rstrip("/")
    paths = [*SITEMAP_PAGES, *(f"/anime/{anime_id}" for anime_id in ids)]
    urls = "\n".join(f"<url><loc>{site}{path}</loc></url>" for path in paths)
    return Response(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n</urlset>\n",
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/genres", response_model=list[str])
async def list_genres(
    db: Annotated[AsyncSession, Depends(get_db)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> list[str]:
    """Returns list of genre names, filtering mature genres when include_mature=false."""
    stmt = select(Genre.name).order_by(Genre.name.asc())
    if not include_mature:
        stmt = stmt.where(~func.lower(Genre.name).in_(list(MATURE_GENRES)))
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.get("/tags", response_model=list[str])
async def list_tags(
    db: Annotated[AsyncSession, Depends(get_db)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> list[str]:
    """Returns list of tag names, filtering adult tags when include_mature=false."""
    stmt = select(Tag.name).order_by(Tag.name.asc())
    if not include_mature:
        stmt = stmt.where(Tag.is_adult.is_(False))
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.get("/anime/{id}", response_model=AnimeDetail)
async def get_anime_detail(
    id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
    current_user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> AnimeDetail:
    """Returns detailed information for a single anime."""
    stmt = (
        select(Anime)
        .where(Anime.id == id)
        .options(selectinload(Anime.genres), selectinload(Anime.tags))
    )
    res = await db.execute(stmt)
    anime = res.scalar_one_or_none()

    if not anime:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime with id {id} not found",
        )

    # Server-side mature content check
    tag_ranks = await load_anime_tag_ranks(db, anime)
    if not include_mature and is_mature_anime(anime, tag_ranks):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime with id {id} not found",
        )

    tag_stmt = (
        select(Tag.name, anime_tags.c.rank, anime_tags.c.is_spoiler)
        .join(anime_tags, anime_tags.c.tag_id == Tag.id)
        .where(anime_tags.c.anime_id == id)
        .order_by(anime_tags.c.rank.desc())
    )
    tag_res = await db.execute(tag_stmt)
    tag_rows = tag_res.all()
    tag_details = [
        TagDetail(name=row[0], rank=row[1], is_spoiler=row[2]) for row in tag_rows
    ]

    detail = serialize_anime_detail(anime, tag_details=tag_details)
    if current_user is not None:
        await record_events(db, [action_row(current_user.id, "view", id)])
    return detail


def season_fields(anime: Anime) -> dict[str, object]:
    """Fields shared by main-story and extra items."""
    return SeasonItem(
        id=anime.id,
        title=(
            anime.title_english
            or anime.title_romaji
            or anime.title_native
            or "Unknown Title"
        ),
        cover_image=anime.cover_image_url,
        cover_color=anime.cover_color,
        format=anime.format,
        year=anime.season_year,
        episodes=anime.episodes,
    ).model_dump()


@router.get("/anime/{id}/seasons", response_model=SeasonsResponse)
async def get_anime_seasons(
    id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    include_mature: Annotated[bool, Query(alias="includeMature")] = False,
) -> SeasonsResponse:
    """Main story (PREQUEL/SEQUEL chain) in release order, plus related extras.

    Mature titles are dropped on the server, and linked titles outside the
    catalog are left out without breaking the chain. A standalone show returns
    empty lists.
    """
    stmt = (
        select(Anime)
        .where(Anime.id == id)
        .options(selectinload(Anime.genres), selectinload(Anime.tags))
    )
    anime = (await db.execute(stmt)).scalar_one_or_none()
    if anime is None or (
        not include_mature
        and is_mature_anime(anime, await load_anime_tag_ranks(db, anime))
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime with id {id} not found",
        )

    main, extras = await load_seasons(db, id, include_mature)
    if len(main) <= 1 and not extras:
        return SeasonsResponse()
    return SeasonsResponse(
        main=[
            MainStoryItem(
                **season_fields(entry), position=index, is_current=entry.id == id
            )
            for index, entry in enumerate(main, start=1)
        ],
        extras=[
            ExtraItem(**season_fields(entry), relation=relation)
            for entry, relation in extras
        ],
    )
