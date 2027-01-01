"""Write a training snapshot: catalog, user lists and rec events as JSON Lines.

The snapshot is the only thing a model training project receives. Users are
pseudonymous, and mature titles (same rule as the rest of the app) are left
out of every file.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.anime import Anime, Genre, Tag, anime_genres, anime_tags
from app.models.list_entry import ListEntry
from app.models.rec_event import RecEvent
from app.services.maturity import mature_anime_clause
from app.services.rec_events import pseudonymous_user_id

SCHEMA_VERSION = 1


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> str:
    """Write rows and return the sha256 of the file contents."""
    digest = hashlib.sha256()
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            line = json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
            digest.update(line.encode())
            fh.write(line)
    return digest.hexdigest()


async def _catalog_rows(db: AsyncSession) -> list[dict[str, Any]]:
    animes = (
        (
            await db.execute(
                select(Anime).where(~mature_anime_clause()).order_by(Anime.id)
            )
        )
        .scalars()
        .all()
    )
    ids = {a.id for a in animes}

    genres: dict[int, list[str]] = defaultdict(list)
    for anime_id, name in await db.execute(
        select(anime_genres.c.anime_id, Genre.name)
        .join(Genre, anime_genres.c.genre_id == Genre.id)
        .order_by(anime_genres.c.anime_id, Genre.name)
    ):
        if anime_id in ids:
            genres[anime_id].append(name)

    tags: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for anime_id, name, rank, is_spoiler in await db.execute(
        select(
            anime_tags.c.anime_id, Tag.name, anime_tags.c.rank, anime_tags.c.is_spoiler
        )
        .join(Tag, anime_tags.c.tag_id == Tag.id)
        .where(Tag.is_adult.is_(False))
        .order_by(anime_tags.c.anime_id, Tag.name)
    ):
        if anime_id in ids:
            tags[anime_id].append(
                {"name": name, "rank": rank, "is_spoiler": bool(is_spoiler)}
            )

    return [
        {
            "id": a.id,
            "id_mal": a.id_mal,
            "title": a.title_english or a.title_romaji or a.title_native,
            "format": a.format,
            "status": a.status,
            "season_year": a.season_year,
            "episodes": a.episodes,
            "duration": a.duration,
            "average_score": a.average_score,
            "popularity": a.popularity,
            "source": a.source,
            "main_studio": a.main_studio,
            "franchise_id": a.franchise_id,
            "genres": genres.get(a.id, []),
            "tags": tags.get(a.id, []),
        }
        for a in animes
    ]


async def _list_rows(db: AsyncSession, ids: set[int]) -> list[dict[str, Any]]:
    entries = (
        await db.execute(select(ListEntry).order_by(ListEntry.user_id, ListEntry.id))
    ).scalars()
    return [
        {
            "user": pseudonymous_user_id(e.user_id),
            "anime_id": e.anime_id,
            "status": e.status,
            "rating": e.rating,
            "progress": e.progress,
            "source": e.source,
            "added_at": e.added_at.isoformat(),
            "updated_at": e.updated_at.isoformat(),
        }
        for e in entries
        if e.anime_id in ids
    ]


def _event_value(e: RecEvent, ids: set[int]) -> str | None:
    """An impression's value is its seed title's id, left out like any other mature title."""
    if e.event_type == "impression" and e.value and int(e.value) not in ids:
        return None
    return e.value


async def _event_rows(db: AsyncSession, ids: set[int]) -> list[dict[str, Any]]:
    events = (await db.execute(select(RecEvent).order_by(RecEvent.id))).scalars()
    return [
        {
            "user": pseudonymous_user_id(e.user_id),
            "event_type": e.event_type,
            "anime_id": e.anime_id,
            "surface": e.surface,
            "request_id": e.request_id,
            "position": e.position,
            "engine_version": e.engine_version,
            "value": _event_value(e, ids),
            "created_at": e.created_at.isoformat(),
        }
        for e in events
        if e.anime_id in ids
    ]


async def write_training_snapshot(
    db: AsyncSession, out_dir: Path, now: datetime | None = None
) -> dict[str, Any]:
    """Write catalog.jsonl, lists.jsonl, events.jsonl and manifest.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    catalog = await _catalog_rows(db)
    ids = {row["id"] for row in catalog}
    lists = await _list_rows(db, ids)
    events = await _event_rows(db, ids)

    files = {}
    for name, rows in (
        ("catalog.jsonl", catalog),
        ("lists.jsonl", lists),
        ("events.jsonl", events),
    ):
        files[name] = {"rows": len(rows), "sha256": _write_jsonl(out_dir / name, rows)}

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "created_at": (now or datetime.now(UTC)).isoformat(),
        "engine_version": settings.REC_ENGINE_VERSION,
        "mature_tag_min_rank": settings.MATURE_TAG_MIN_RANK,
        "catalog_hash": files["catalog.jsonl"]["sha256"],
        "files": files,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest
