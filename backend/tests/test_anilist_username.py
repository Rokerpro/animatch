"""Tests for reading a public AniList list by username."""

import json

import httpx
import pytest
import respx
from fastapi import HTTPException

from app.models.anime import Anime
from app.recs.engine import get_index, rebuild_index_from_db, set_index
from app.services import anilist_list
from app.services.anilist import ANILIST_GRAPHQL_URL
from app.services.anilist_list import fetch_anilist_anime_list
from app.services.mal_import import MALAnime
from app.services.taste_card import match_list

NOT_FOUND = {
    "errors": [{"message": "User not found", "status": 404}],
    "data": {"MediaListCollection": None},
}


def _entry(
    media_id: int, status: str = "COMPLETED", score: int = 0, progress: int = 1
) -> dict:
    return {
        "mediaId": media_id,
        "status": status,
        "progress": progress,
        "score": score,
        "media": {"title": {"romaji": f"Title {media_id}", "english": None}},
    }


def _reply(*groups: list[dict]) -> httpx.Response:
    lists = [{"entries": entries} for entries in groups]
    collection = {"user": {"name": "someone"}, "lists": lists}
    return httpx.Response(200, json={"data": {"MediaListCollection": collection}})


@pytest.mark.asyncio
@respx.mock
async def test_statuses_scores_and_custom_lists():
    route = respx.post(ANILIST_GRAPHQL_URL).mock(
        return_value=_reply(
            [
                _entry(1, "CURRENT", 0),
                _entry(2, "COMPLETED", 1),
                _entry(3, "REPEATING", 45),
                _entry(4, "PAUSED", 100),
                _entry(5, "DROPPED", 44),
                _entry(6, "PLANNING", 65),
                _entry(7, "SOMETHING_NEW", 80),
            ],
            [_entry(3, "REPEATING", 45)],
        )
    )
    total, entries = await fetch_anilist_anime_list("someone")
    assert total == 7
    assert [(e.anime_id, e.status, e.rating) for e in entries] == [
        (1, "watching", None),
        (2, "completed", 1),
        (3, "completed", 5),
        (4, "on_hold", 10),
        (5, "dropped", 4),
        (6, "planning", 7),
    ]
    assert all(e.mal_id is None for e in entries)
    sent = json.loads(route.calls[0].request.content)
    assert sent["variables"] == {"name": "someone"}
    assert "someone" not in sent["query"]


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("upstream", "status", "detail"),
    [
        (httpx.Response(404, json=NOT_FOUND), 404, "No public AniList list found for"),
        (httpx.Response(200, json=NOT_FOUND), 404, "No public AniList list found for"),
        (httpx.Response(429), 503, "AniList is busy. Try again in a minute."),
        (httpx.Response(500), 502, "did not return the list"),
        (httpx.Response(200, text="<html>"), 502, "unreadable"),
        (httpx.Response(200, json=[]), 502, "unreadable"),
        (httpx.ConnectError("down"), 502, "Could not reach AniList"),
        (_reply([]), 400, "no anime"),
        (_reply([_entry(1), _entry(2), _entry(3)]), 413, "more than 2"),
    ],
)
async def test_upstream_errors(monkeypatch, upstream, status, detail):
    monkeypatch.setattr(anilist_list, "MAX_ANIME_ENTRIES", 2)
    route = respx.post(ANILIST_GRAPHQL_URL).mock(side_effect=[upstream])
    with pytest.raises(HTTPException) as err:
        await fetch_anilist_anime_list("someone")
    assert err.value.status_code == status
    assert detail in err.value.detail
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_import_matches_catalog_ids(
    client, seeded_catalog, register_user, db_session
):
    # 777 has no MAL id, and 888 is a MAL id that belongs to another title.
    db_session.add(Anime(id=777, title_romaji="AniList only", episodes=12))
    db_session.add(Anime(id=778, id_mal=888, title_romaji="Wrong match"))
    await db_session.commit()
    headers = {"X-CSRF-Token": await register_user("anilist-import@example.com")}
    respx.post(ANILIST_GRAPHQL_URL).mock(
        return_value=_reply([_entry(777, score=90), _entry(888), _entry(16498)])
    )
    body = {"username": "someone", "service": "anilist"}
    expected = {
        "total_entries": 3,
        "to_import": 2,
        "skipped_existing": 0,
        "unmatched_count": 1,
        "unmatched": [{"title": "Title 888", "mal_id": None}],
    }

    preview = await client.post(
        "/api/list/import/username?dry_run=true", json=body, headers=headers
    )
    assert preview.status_code == 200, preview.text
    assert preview.json() == expected
    assert (await client.get("/api/list")).json()["items"] == []

    done = await client.post("/api/list/import/username", json=body, headers=headers)
    assert done.json() == expected
    rows = {r["animeId"]: r for r in (await client.get("/api/list")).json()["items"]}
    assert rows.keys() == {777, 16498}
    assert rows[777]["source"] == "anilist_import"
    assert (rows[777]["rating"], rows[777]["progress"]) == (9, 12)

    again = await client.post("/api/list/import/username", json=body, headers=headers)
    assert again.json()["skipped_existing"] == 2


@pytest.mark.asyncio
async def test_matching_drops_unknown_and_mature_titles(
    client, seeded_catalog, db_session
):
    before = get_index()
    try:
        index = await rebuild_index_from_db(db_session)
        index.get(5114).is_mature = True
        # 52991 is only a MAL id here, so it must not match title 154587.
        entries = [
            MALAnime(None, "", "completed", 9, anime_id=i)
            for i in (154587, 5114, 52991, 113425)
        ]
        assert await match_list(db_session, entries, index) == [
            {"anime_id": 154587, "status": "completed", "rating": 9}
        ]
    finally:
        set_index(before)
