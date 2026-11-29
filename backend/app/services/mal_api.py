"""Read a public MyAnimeList anime list through the official MAL API v2.

Public lists only need the app's client ID (sent as `X-MAL-CLIENT-ID`), so the
user never signs in to MyAnimeList.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import settings
from app.services.mal_import import MAX_ANIME_ENTRIES, STATUS_MAP, MALAnime

logger = logging.getLogger(__name__)

MAL_API_BASE = "https://api.myanimelist.net/v2"
PAGE_SIZE = 1000
MAX_PAGES = MAX_ANIME_ENTRIES // PAGE_SIZE + 1


def _error(status_code: int, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=message)


def _parse_item(item: dict[str, Any]) -> MALAnime | None:
    node = item.get("node") or {}
    list_status = item.get("list_status") or {}
    try:
        mal_id = int(node.get("id"))
    except (TypeError, ValueError):
        return None
    if mal_id <= 0:
        return None
    mapped_status = STATUS_MAP.get(str(list_status.get("status") or "").lower())
    if mapped_status is None:
        return None
    try:
        score = int(list_status.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    try:
        progress = max(0, int(list_status.get("num_episodes_watched") or 0))
    except (TypeError, ValueError):
        progress = 0
    return MALAnime(
        mal_id=mal_id,
        title=str(node.get("title") or ""),
        status=mapped_status,
        rating=score if 1 <= score <= 10 else None,
        progress=progress,
    )


async def fetch_user_anime_list(
    username: str, client: httpx.AsyncClient | None = None
) -> tuple[int, list[MALAnime]]:
    """Fetch every entry on a public list, keeping the last duplicate MAL ID."""
    client_id = settings.MAL_CLIENT_ID.strip()
    if not client_id:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "MyAnimeList username import is not configured.",
        )

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=settings.MAL_TIMEOUT_SECONDS)
    url: str | None = f"{MAL_API_BASE}/users/{username}/animelist"
    params: dict[str, str | int] | None = {
        "fields": "list_status",
        "limit": PAGE_SIZE,
        "nsfw": "true",
    }
    entries: dict[int, MALAnime] = {}
    total_entries = 0
    try:
        for _ in range(MAX_PAGES):
            if url is None:
                break
            try:
                response = await http.get(
                    url, params=params, headers={"X-MAL-CLIENT-ID": client_id}
                )
            except httpx.HTTPError as exc:
                logger.warning("MyAnimeList request failed: %s", exc)
                raise _error(
                    status.HTTP_502_BAD_GATEWAY,
                    "Could not reach MyAnimeList. Try again in a moment.",
                ) from exc

            if response.status_code == status.HTTP_404_NOT_FOUND:
                raise _error(
                    status.HTTP_404_NOT_FOUND,
                    f"No MyAnimeList user named {username}.",
                )
            if response.status_code == status.HTTP_403_FORBIDDEN:
                raise _error(
                    status.HTTP_400_BAD_REQUEST,
                    "This MyAnimeList list is private. Make it public or upload "
                    "your export file instead.",
                )
            if response.status_code != status.HTTP_200_OK:
                logger.warning(
                    "MyAnimeList returned %s for a list request",
                    response.status_code,
                )
                raise _error(
                    status.HTTP_502_BAD_GATEWAY,
                    "MyAnimeList did not return the list. Try again in a moment.",
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise _error(
                    status.HTTP_502_BAD_GATEWAY,
                    "MyAnimeList sent an unreadable response.",
                ) from exc

            for item in payload.get("data") or []:
                total_entries += 1
                if total_entries > MAX_ANIME_ENTRIES:
                    raise _error(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        "This list has more than 5000 anime entries.",
                    )
                parsed = _parse_item(item)
                if parsed is not None:
                    entries[parsed.mal_id] = parsed

            next_url = (payload.get("paging") or {}).get("next")
            # Only follow pagination links that stay on the MAL API host.
            url = (
                next_url
                if isinstance(next_url, str) and next_url.startswith(f"{MAL_API_BASE}/")
                else None
            )
            params = None
    finally:
        if owns_client:
            await http.aclose()

    if total_entries == 0:
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "This MyAnimeList list has no anime on it.",
        )
    return total_entries, list(entries.values())
