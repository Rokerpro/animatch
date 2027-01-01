"""Tests for picking one title from the signed-in user's planning list."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.anime import Anime
from app.models.list_entry import ListEntry
from app.models.rec_event import RecEvent
from app.models.rec_feedback import RecFeedback
from app.models.user import User
from app.recs import engine
from app.recs.engine import PLANNED_NO_TASTE_REASON, rebuild_index_from_db

FRIEREN, TITAN, FMAB, NARUTO, ONE_PIECE = 154587, 16498, 5114, 20, 21
DEATH_NOTE, STEINS_GATE, REDO_OF_HEALER = 1535, 9253, 113425


@pytest.fixture
async def indexed(seeded_catalog, db_session: AsyncSession) -> None:
    await rebuild_index_from_db(db_session)


@pytest.fixture
def save(db_session: AsyncSession, register_user):
    """Register a user with the given entries, as (anime_id, status, rating)."""

    async def run(email: str, *entries: tuple[int, str, int | None]) -> User:
        await register_user(email)
        user = (
            await db_session.execute(select(User).where(User.email == email))
        ).scalar_one()
        db_session.add_all(
            ListEntry(user_id=user.id, anime_id=anime_id, status=status, rating=rating)
            for anime_id, status, rating in entries
        )
        await db_session.commit()
        return user

    return run


@pytest.mark.asyncio
async def test_pick_needs_sign_in_and_bounded_input(client, indexed, save):
    assert (await client.get("/api/recs/pick")).status_code == 401
    await save("pick-input@example.com")
    for params in ({"seen": ["x"]}, {"seen": list(range(201))}):
        assert (await client.get("/api/recs/pick", params=params)).status_code == 422


@pytest.mark.asyncio
async def test_pick_is_null_without_planned_titles_of_your_own(client, indexed, save):
    await save("pick-other@example.com", (NARUTO, "planning", None))
    await save("pick-empty@example.com", (FRIEREN, "completed", 9))
    response = await client.get("/api/recs/pick")
    assert response.status_code == 200 and response.json() is None


@pytest.mark.asyncio
async def test_pick_skips_mature_unreleased_and_not_interested(
    client, indexed, save, db_session
):
    user = await save(
        "pick-skips@example.com",
        (REDO_OF_HEALER, "planning", None),
        (ONE_PIECE, "planning", None),
        (NARUTO, "planning", None),
    )
    db_session.add(RecFeedback(user_id=user.id, anime_id=NARUTO))
    (await db_session.get(Anime, ONE_PIECE)).status = "NOT_YET_RELEASED"
    await db_session.commit()
    await rebuild_index_from_db(db_session)

    assert (await client.get("/api/recs/pick")).json() is None
    allowed = await client.get("/api/recs/pick?includeMature=true")
    assert allowed.json()["id"] == REDO_OF_HEALER


@pytest.mark.asyncio
async def test_pick_without_taste_ranks_by_quality_and_says_so(
    client, indexed, save, monkeypatch, db_session
):
    monkeypatch.setattr(engine, "PLANNED_PICK_POOL", 1)
    await save(
        "pick-cold@example.com",
        (NARUTO, "planning", None),
        (FMAB, "planning", None),
    )
    picked = (await client.get("/api/recs/pick")).json()
    assert picked["id"] == FMAB
    assert picked["reason"] == PLANNED_NO_TASTE_REASON
    assert picked["coverImage"]
    assert (await db_session.execute(select(RecEvent))).first() is None


@pytest.mark.asyncio
async def test_pick_follows_taste_and_explains_it(client, indexed, save, monkeypatch):
    monkeypatch.setattr(engine, "PLANNED_PICK_POOL", 1)
    await save(
        "pick-taste@example.com",
        (DEATH_NOTE, "completed", 10),
        (NARUTO, "completed", 2),
        (STEINS_GATE, "planning", None),
        (FMAB, "planning", None),
    )
    best = (await client.get("/api/recs/pick")).json()
    assert best["id"] == STEINS_GATE
    assert best["reason"].startswith("Because you liked Death Note")

    # A planned title unlike the user's favourites does not claim otherwise.
    other = (await client.get(f"/api/recs/pick?seen={STEINS_GATE}")).json()
    assert other["id"] == FMAB
    assert "Because you liked" not in other["reason"]


@pytest.mark.asyncio
async def test_pick_another_shows_every_title_then_starts_over(client, indexed, save):
    planned = {FRIEREN, TITAN, NARUTO}
    await save("pick-again@example.com", *((i, "planning", None) for i in planned))
    seen: list[int] = []
    for _ in planned:
        picked = (await client.get("/api/recs/pick", params={"seen": seen})).json()
        seen.append(picked["id"])
    assert set(seen) == planned

    again = (await client.get("/api/recs/pick", params={"seen": seen})).json()
    assert again["id"] in planned - {seen[-1]}


@pytest.mark.asyncio
async def test_pick_repeats_the_only_planned_title(client, indexed, save):
    await save("pick-one@example.com", (NARUTO, "planning", None))
    picked = (await client.get(f"/api/recs/pick?seen={NARUTO}")).json()
    assert picked["id"] == NARUTO
