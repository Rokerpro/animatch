"""Read a public AniList anime list by username.

AniList needs no key. Its media ids are this catalog's `Anime.id`.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import settings
from app.services.anilist import ANILIST_GRAPHQL_URL
from app.services.mal_import import MAX_ANIME_ENTRIES, MALAnime

logger = logging.getLogger(__name__)

LIST_QUERY = """
query ($name: String) {
  MediaListCollection(userName: $name, type: ANIME) {
    user { name }
    lists {
      entries {
        mediaId
        status
        progress
        score(format: POINT_100)
        media { title { romaji english } }
      }
    }
  }
}
"""

STATUS_MAP = {
    "CURRENT": "watching",
    "COMPLETED": "completed",
    "REPEATING": "completed",
    "PAUSED": "on_hold",
    "DROPPED": "dropped",
    "PLANNING": "planning",
}


def _rating(score: float | None) -> int | None:
    """Turn a 0-100 score into 1-10, rounding half up. 0 means unrated."""
    if not score:
        return None
    return min(10, max(1, (int(score) + 5) // 10))


def _parse_entry(entry: dict[str, Any]) -> MALAnime | None:
    mapped_status = STATUS_MAP.get(entry.get("status") or "")
    if mapped_status is None:
        return None
    title = (entry.get("media") or {}).get("title") or {}
    return MALAnime(
        mal_id=None,
        anime_id=int(entry["mediaId"]),
        title=title.get("english") or title.get("romaji") or "",
        status=mapped_status,
        rating=_rating(entry.get("score")),
        progress=max(0, int(entry.get("progress") or 0)),
    )


async def fetch_anilist_anime_list(username: str) -> tuple[int, list[MALAnime]]:
    """Fetch every entry on a public list, counting each title once.

    One plain request: the sync client waits out rate limits, a visitor should not.
    """
    try:
        async with httpx.AsyncClient(timeout=settings.MAL_TIMEOUT_SECONDS) as http:
            response = await http.post(
                ANILIST_GRAPHQL_URL,
                json={"query": LIST_QUERY, "variables": {"name": username}},
            )
    except httpx.HTTPError as exc:
        logger.warning("AniList list request failed: %s", exc)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Could not reach AniList. Try again in a moment.",
        ) from exc

    not_found = HTTPException(
        status.HTTP_404_NOT_FOUND, f"No public AniList list found for {username}."
    )
    if response.status_code == status.HTTP_404_NOT_FOUND:
        raise not_found
    if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AniList is busy. Try again in a minute.",
        )
    if response.status_code != status.HTTP_200_OK:
        logger.warning("AniList returned %s for a list request", response.status_code)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "AniList did not return the list. Try again in a moment.",
        )

    try:
        collection = (response.json().get("data") or {}).get("MediaListCollection")
        if collection is None:
            raise not_found
        # Custom lists repeat entries that are already in a status list.
        unique = {
            entry["mediaId"]: entry
            for group in collection.get("lists") or []
            for entry in group.get("entries") or []
        }
        entries = [
            parsed for entry in unique.values() if (parsed := _parse_entry(entry))
        ]
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "AniList sent an unreadable response."
        ) from exc

    if len(unique) > MAX_ANIME_ENTRIES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"This list has more than {MAX_ANIME_ENTRIES} anime entries.",
        )
    if not unique:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This AniList list has no anime on it."
        )
    return len(unique), entries
