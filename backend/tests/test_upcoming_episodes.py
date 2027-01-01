"""Tests for the next-episode lookup on the user's list."""

import time

import httpx
import pytest
import respx
from sqlalchemy import update

from app.models.anime import Anime
from app.models.list_entry import ListEntry
from app.models.user import User
from app.services.airing import next_episodes
from app.services.anilist import ANILIST_GRAPHQL_URL


def _reply(*media: tuple[int, tuple[int, int] | None]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "data": {
                "Page": {
                    "media": [
                        {
                            "id": i,
                            "nextAiringEpisode": up
                            and {"episode": up[0], "airingAt": up[1]},
                        }
                        for i, up in media
                    ]
                }
            }
        },
    )


@pytest.mark.asyncio
@respx.mock
async def test_schedules_are_cached_and_past_ones_dropped():
    soon = int(time.time()) + 3600
    route = respx.post(ANILIST_GRAPHQL_URL).mock(
        return_value=_reply((1, (5, soon)), (2, None), (3, (9, soon - 7200)))
    )
    assert await next_episodes([1, 2, 3, 4]) == {1: (5, soon)}
    assert await next_episodes([1, 2, 3, 4]) == {1: (5, soon)}
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(429),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"data": None}),
        httpx.ConnectTimeout("slow"),
    ],
)
async def test_failure_means_no_countdown_and_a_pause(failure):
    route = respx.post(ANILIST_GRAPHQL_URL).mock(side_effect=[failure])
    assert await next_episodes([1]) == {}
    assert await next_episodes([1]) == {}
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_no_titles_means_no_request():
    assert await next_episodes([]) == {}


@pytest.mark.asyncio
@respx.mock
async def test_endpoint_covers_only_own_unfinished_watching_titles(
    client, seeded_catalog, register_user, db_session
):
    assert (await client.get("/api/list/upcoming")).status_code == 401
    await register_user("other@example.com")
    client.cookies.clear()
    await register_user("me@example.com")
    ids = list(
        await db_session.scalars(
            Anime.__table__.select()
            .with_only_columns(Anime.id)
            .where(Anime.is_adult.is_(False))
            .order_by(Anime.id)
            .limit(5)
        )
    )
    adult = await db_session.scalar(
        Anime.__table__.select()
        .with_only_columns(Anime.id)
        .where(Anime.is_adult.is_(True))
        .limit(1)
    )
    await db_session.execute(update(Anime).values(status="RELEASING"))
    await db_session.execute(
        update(Anime).where(Anime.id == ids[1]).values(status="FINISHED")
    )
    users = {
        email: user_id
        for email, user_id in await db_session.execute(
            User.__table__.select().with_only_columns(User.email, User.id)
        )
    }
    me, other = users["me@example.com"], users["other@example.com"]
    db_session.add_all(
        [
            ListEntry(user_id=me, anime_id=ids[0], status="watching"),
            ListEntry(user_id=me, anime_id=ids[1], status="watching"),
            ListEntry(user_id=me, anime_id=ids[2], status="planning"),
            ListEntry(user_id=me, anime_id=ids[4], status="watching"),
            ListEntry(user_id=me, anime_id=adult, status="watching"),
            ListEntry(user_id=other, anime_id=ids[3], status="watching"),
        ]
    )
    await db_session.commit()

    now = int(time.time())
    asked: list[set[int]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        import json

        wanted = json.loads(request.content)["variables"]["ids"]
        asked.append(set(wanted))
        return _reply(
            *((i, (3, now + (9000 if i == ids[0] else 5000))) for i in wanted)
        )

    respx.post(ANILIST_GRAPHQL_URL).mock(side_effect=answer)
    response = await client.get("/api/list/upcoming")
    assert response.status_code == 200, response.text
    assert asked == [{ids[0], ids[4]}]
    assert [item["animeId"] for item in response.json()] == [ids[4], ids[0]]
    assert response.json()[0]["episode"] == 3
    assert response.json()[0]["airingAt"].endswith(("Z", "+00:00"))

    await client.get("/api/list/upcoming?includeMature=true")
    assert asked[-1] == {adult}
