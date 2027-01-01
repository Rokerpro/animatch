"""When the next episode of an airing title comes out, straight from AniList.

Schedules shift from week to week, so they are cached briefly instead of stored.
"""

from __future__ import annotations

import logging
import time

import httpx

from app.core.ttl_cache import TTLCache
from app.services.anilist import ANILIST_GRAPHQL_URL

logger = logging.getLogger(__name__)

# AniList's page size, so one request always covers a lookup.
MAX_TITLES = 50
TIMEOUT_SECONDS = 5.0
RETRY_AFTER_SECONDS = 60.0

NEXT_EPISODE_QUERY = """
query ($ids: [Int]) {
  Page(perPage: 50) {
    media(id_in: $ids, type: ANIME) {
      id
      nextAiringEpisode { episode airingAt }
    }
  }
}
"""

# (episode, unix time). Titles without a schedule are cached as (0, 0).
_cache: TTLCache[tuple[int, int]] = TTLCache(max_entries=2048, ttl_seconds=3 * 3600)
_retry_at = 0.0


def reset_airing_state() -> None:
    global _retry_at
    _cache.clear()
    _retry_at = 0.0


async def _fetch(anime_ids: list[int]) -> dict[int, tuple[int, int]]:
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
        response = await http.post(
            ANILIST_GRAPHQL_URL,
            json={"query": NEXT_EPISODE_QUERY, "variables": {"ids": anime_ids}},
        )
    response.raise_for_status()
    found = dict.fromkeys(anime_ids, (0, 0))
    for media in response.json()["data"]["Page"]["media"]:
        if upcoming := media.get("nextAiringEpisode"):
            found[int(media["id"])] = (
                int(upcoming["episode"]),
                int(upcoming["airingAt"]),
            )
    return found


async def next_episodes(anime_ids: list[int]) -> dict[int, tuple[int, int]]:
    """Map title ids to (episode, unix time). Titles with nothing ahead are left out.

    The countdown is an extra, so when AniList fails it is simply missing.
    """
    global _retry_at
    known = {i: hit for i in anime_ids[:MAX_TITLES] if (hit := _cache.get(i))}
    missing = [i for i in anime_ids[:MAX_TITLES] if i not in known]
    if missing and time.monotonic() >= _retry_at:
        try:
            fetched = await _fetch(missing)
        except (
            httpx.HTTPError,
            AttributeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            logger.warning("AniList schedule request failed: %s", type(exc).__name__)
            _retry_at = time.monotonic() + RETRY_AFTER_SECONDS
        else:
            for anime_id, upcoming in fetched.items():
                _cache.set(anime_id, upcoming)
            known |= fetched
    now = time.time()
    return {i: upcoming for i, upcoming in known.items() if upcoming[1] > now}
