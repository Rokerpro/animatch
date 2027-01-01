"""Tests for taste cards and compatibility."""

import json
from datetime import timedelta
from io import BytesIO

import httpx
import numpy as np
import pytest
import respx
from PIL import Image
from sqlalchemy import func, select

from app.api import cards
from app.core.config import settings
from app.core.throttle import reset_throttle_state
from app.models.taste_card import TasteCard
from app.recs.engine import get_index, rebuild_index_from_db, set_index
from app.recs.vectors import VectorIndex
from app.services.mal_import import MALAnime
from app.services.taste_card import build_compat, match_list, match_percent

GENRES = ["Action", "Drama", "Comedy", "Romance"]


def _items() -> list[dict]:
    """40 plain titles, then a mature one (id 41) that no card may show."""
    items = [
        {
            "id": i,
            "title_english": f"Show {i}",
            "average_score": 60 + i % 30,
            "popularity": 1000 * i,
            "episodes": 12,
            "duration": 24,
            "season_year": 2000 + i % 20,
            "status": "FINISHED",
            "format": "TV",
            "genres": [GENRES[i % 4], GENRES[(i // 4) % 4]],
            "tags": [
                {"name": f"Theme {i % 5}", "rank": 80},
                {"name": "Heterosexual" if i % 4 == 0 else "Travel", "rank": 90},
            ],
        }
        for i in range(1, 41)
    ]
    items.append(
        {**items[0], "id": 41, "title_english": "Hidden Show", "genres": ["Ecchi"]}
    )
    return items


@pytest.fixture
def catalog(monkeypatch):
    """Index the titles and make MAL ids equal catalog ids."""
    before = get_index()
    set_index(VectorIndex.build(_items()))
    reset_throttle_state()
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")

    async def match(_db, entries, index):
        return [
            {"anime_id": rec.id, "status": e.status, "rating": e.rating}
            for e in entries
            if (rec := index.get(e.anime_id or e.mal_id)) and not rec.is_mature
        ]

    monkeypatch.setattr(cards, "match_list", match)
    yield
    set_index(before)
    reset_throttle_state()


@pytest.fixture
def mal(monkeypatch):
    lists = {
        "alice": {i: 10 if i % 4 == 0 else 5 for i in range(1, 13)} | {41: 1},
        "bob": {i: 9 if i % 4 == 1 else 4 for i in range(5, 20)},
        "newbie": {1: 8},
    }
    calls: list[str] = []

    async def fetch(username):
        calls.append(username)
        entries = [
            MALAnime(mal_id=i, title="", status="completed", rating=r, progress=12)
            for i, r in lists[username.lower()].items()
        ]
        return len(entries), entries

    monkeypatch.setattr(cards, "fetch_user_anime_list", fetch)
    return calls


@pytest.fixture
def anilist(monkeypatch):
    """AniList also has an "alice", with different ratings."""
    lists = {"alice": {i: 3 + i % 7 for i in range(3, 15)} | {41: 1}, "newbie": {1: 8}}

    async def fetch(username):
        entries = [
            MALAnime(None, "", "completed", rating, anime_id=i)
            for i, rating in lists[username.lower()].items()
        ]
        return len(entries), entries

    monkeypatch.setattr(cards, "fetch_anilist_anime_list", fetch)


@pytest.mark.asyncio
async def test_card_is_built_saved_and_reused(client, catalog, mal, db_session):
    first = await client.post("/api/cards", json={"mal_username": "Alice"})
    assert first.status_code == 200, first.text
    body = first.json()
    card = body["card"]
    assert card["username"] == "Alice"
    assert card["topGenres"][0] == "Action"
    assert card["archetype"] == "The Frontliner"
    assert card["ratedCount"] == 12
    assert card["topTags"] and "Heterosexual" not in card["topTags"]
    assert card["unusualOpinion"]["rating"] in (5, 10)
    assert len(card["picks"]) == 5
    assert all(pick["id"] > 12 for pick in card["picks"])
    assert "Hidden Show" not in first.text and "Ecchi" not in first.text

    again = await client.post("/api/cards", json={"mal_username": "alice"})
    assert again.json()["slug"] == body["slug"]
    assert mal == ["Alice"]
    assert (await client.get(f"/api/cards/{body['slug']}")).json() == again.json()
    assert (await client.get("/api/cards/missing")).status_code == 404


@pytest.mark.asyncio
async def test_old_card_is_refreshed_under_the_same_link(
    client, catalog, mal, db_session, monkeypatch
):
    slug = (await client.post("/api/cards", json={"mal_username": "alice"})).json()[
        "slug"
    ]
    monkeypatch.setattr(cards, "FRESH_FOR", timedelta(0))
    again = await client.post("/api/cards", json={"mal_username": "alice"})
    assert again.json()["slug"] == slug
    assert len(mal) == 2
    assert await db_session.scalar(select(func.count(TasteCard.id))) == 1


@pytest.mark.asyncio
async def test_compat_is_the_same_both_ways(client, catalog, mal):
    ab = await client.post("/api/compat", json={"a": "alice", "b": "bob"})
    assert ab.status_code == 200, ab.text
    ba = await client.post("/api/compat", json={"a": "Bob", "b": "Alice"})
    assert ab.json()["slug"] == ba.json()["slug"]
    compat = ab.json()["compat"]
    assert 0 <= compat["match"] <= 100
    assert compat["sharedCount"] == 8
    assert {compat["disagreement"]["ratingA"], compat["disagreement"]["ratingB"]} in (
        {10, 4},
        {5, 9},
    )
    assert all(title["id"] > 19 for title in compat["watchTogether"])
    assert "Hidden Show" not in ab.text


@pytest.mark.asyncio
async def test_same_name_on_both_sites_keeps_two_cards(
    client, catalog, mal, anilist, db_session
):
    body = {"username": "Alice", "service": "anilist"}
    from_anilist = await client.post("/api/cards", json=body)
    assert from_anilist.status_code == 200, from_anilist.text
    assert from_anilist.json()["card"]["service"] == "anilist"
    assert "Hidden Show" not in from_anilist.text
    assert mal == []

    from_mal = await client.post("/api/cards", json={"mal_username": "Alice"})
    assert from_mal.json()["card"]["service"] == "mal"
    assert from_mal.json()["slug"] != from_anilist.json()["slug"]
    reused = await client.post("/api/cards", json={"username": "alice"})
    assert reused.json()["slug"] == from_mal.json()["slug"]
    subjects = await db_session.scalars(select(TasteCard.subject))
    assert set(subjects) == {"alice", "anilist:alice"}


@pytest.mark.asyncio
async def test_compat_across_sites(client, catalog, mal, anilist, db_session):
    body = {"a": "bob", "b": "Alice", "b_service": "anilist"}
    first = await client.post("/api/compat", json=body)
    assert first.status_code == 200, first.text
    compat = first.json()["compat"]
    # "anilist:alice" sorts before "bob"; each name keeps its own site and list.
    assert (compat["usernameA"], compat["serviceA"]) == ("Alice", "anilist")
    assert (compat["usernameB"], compat["serviceB"]) == ("bob", "mal")
    assert mal == ["bob"]
    assert compat["sharedCount"] == 10

    flipped = {"a": "alice", "b": "BOB", "a_service": "anilist"}
    again = await client.post("/api/compat", json=flipped)
    assert again.json()["slug"] == first.json()["slug"]
    assert await db_session.scalar(select(TasteCard.subject)) == "anilist:alice|bob"

    same_name = {"a": "alice", "b": "alice", "b_service": "anilist"}
    assert (await client.post("/api/compat", json=same_name)).status_code == 200
    same_person = {**same_name, "a_service": "anilist"}
    assert (await client.post("/api/compat", json=same_person)).status_code == 422


@pytest.mark.asyncio
async def test_payload_saved_before_services_still_loads(
    client, catalog, mal, db_session
):
    card = await client.post("/api/cards", json={"username": "alice"})
    compat = await client.post("/api/compat", json={"a": "alice", "b": "bob"})
    for row in await db_session.scalars(select(TasteCard)):
        row.payload = {k: v for k, v in row.payload.items() if "service" not in k}
    await db_session.commit()
    for kind, saved in (("card", card.json()), ("compat", compat.json())):
        loaded = (await client.get(f"/api/cards/{saved['slug']}")).json()
        assert loaded[kind] == saved[kind]


def test_identical_lists_match_fully(catalog):
    items = [
        {"anime_id": i, "status": "completed", "rating": 4 + i % 6}
        for i in range(1, 11)
    ]
    assert build_compat("a1", "b1", items, items, get_index()).match == 100


def test_match_percent_is_symmetric_and_bounded():
    a, b = np.array([1.0, 0.0]), np.array([-1.0, 0.0])
    ratings_a, ratings_b = {1: 10, 2: 1}, {1: 1, 2: 10}
    assert match_percent(a, b, ratings_a, ratings_b) == 0
    assert match_percent(a, a, ratings_a, ratings_b) == match_percent(
        a, a, ratings_b, ratings_a
    )
    assert match_percent(a, a, {1: 5}, {2: 5}) == 100


@pytest.mark.asyncio
async def test_bad_requests(client, catalog, mal, anilist):
    few = await client.post("/api/cards", json={"mal_username": "newbie"})
    assert few.status_code == 400
    assert "at least 5" in few.json()["detail"]
    assert "MyAnimeList" in few.json()["detail"]
    few = await client.post(
        "/api/cards", json={"username": "newbie", "service": "anilist"}
    )
    assert few.status_code == 400
    assert "on AniList" in few.json()["detail"]
    for body in ({"mal_username": "no/slash"}, {"mal_username": "x"}):
        assert (await client.post("/api/cards", json=body)).status_code == 422
    same = await client.post("/api/compat", json={"a": "alice", "b": "ALICE"})
    assert same.status_code == 422


@pytest.mark.asyncio
async def test_creating_cards_is_rate_limited(client, catalog, mal, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_CARDS_PER_MINUTE", 1)
    body = {"mal_username": "alice"}
    assert (await client.post("/api/cards", json=body)).status_code == 200
    assert (await client.post("/api/cards", json=body)).status_code == 429


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            {"archetype": "The Hype Pilot", "tagline": "Go.", "roast": "You yell."},
            "The Hype Pilot",
        ),
        ({"archetype": "x" * 200, "tagline": "Go.", "roast": "Hm."}, "The Frontliner"),
        (None, "The Frontliner"),
    ],
)
async def test_gemini_copy_with_fallback(
    client, catalog, mal, monkeypatch, reply, expected
):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "key")
    response = (
        httpx.Response(500)
        if reply is None
        else httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]
            },
        )
    )
    with respx.mock:
        respx.post(host="generativelanguage.googleapis.com").mock(return_value=response)
        card = await client.post("/api/cards", json={"mal_username": "alice"})
    assert card.json()["card"]["archetype"] == expected


@pytest.mark.asyncio
async def test_image_and_share_page(client, catalog, mal, db_session):
    created = await client.post("/api/cards", json={"mal_username": "alice"})
    slug = created.json()["slug"]
    image = await client.get(f"/api/cards/{slug}/image")
    assert image.headers["content-type"] == "image/png"
    assert Image.open(BytesIO(image.content)).size == (1200, 630)

    row = await db_session.scalar(select(TasteCard))
    row.payload = {**row.payload, "roast": '"><script>alert(1)</script>'}
    await db_session.commit()
    page = await client.get(f"/api/cards/{slug}/share")
    assert "<script>" not in page.text
    assert f"/api/cards/{slug}/image" in page.text
    assert f"url={settings.FRONTEND_URL}/card/{slug}" in page.text
    for response in (image, page, await client.get(f"/api/cards/{slug}")):
        assert response.headers["x-robots-tag"] == "noindex"


@pytest.mark.asyncio
async def test_list_matching_drops_unknown_and_mature_titles(
    client, seeded_catalog, db_session
):
    index = await rebuild_index_from_db(db_session)
    index.get(5114).is_mature = True
    entries = [
        MALAnime(mal_id=i, title="", status="completed", rating=9, progress=1)
        for i in (16498, 5114, 999999)
    ]
    assert await match_list(db_session, entries, index) == [
        {"anime_id": 16498, "status": "completed", "rating": 9}
    ]


@pytest.mark.asyncio
async def test_deleted_card_is_gone_and_a_new_one_gets_a_new_link(client, catalog, mal):
    body = {"mal_username": "alice"}
    slug = (await client.post("/api/cards", json=body)).json()["slug"]
    assert (await client.delete(f"/api/cards/{slug}")).status_code == 204
    for path in ("", "/image", "/share"):
        assert (await client.get(f"/api/cards/{slug}{path}")).status_code == 404
    assert (await client.delete(f"/api/cards/{slug}")).status_code == 404
    assert (await client.post("/api/cards", json=body)).json()["slug"] != slug
