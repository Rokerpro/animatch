"""API integration tests for recommendation endpoints."""

from __future__ import annotations

import logging
import re

import pytest
from httpx import AsyncClient

from app.recs.vectors import VectorIndex


def _detail_message(detail: str | list[dict]) -> str:
    if isinstance(detail, str):
        return detail
    return "; ".join(item["msg"] for item in detail if isinstance(item.get("msg"), str))


@pytest.fixture
def start_index(monkeypatch):
    from app.api import recs

    items = []
    for anime_id, franchise, title in [
        (1, 10, "Seed One"),
        (2, 10, "Seed One sequel"),
        (3, 30, "Seed Two"),
        (4, 40, "Seed Three"),
        (5, 50, "Candidate Five"),
        (6, 60, "Candidate Six"),
        (7, 70, "Mature Seed"),
        (8, 80, "Candidate Eight"),
        (9, 90, "Candidate Nine"),
        (11, 110, "Candidate Eleven"),
    ]:
        items.append(
            {
                "id": anime_id,
                "title_english": title,
                "franchise_id": franchise,
                "average_score": 80,
                "popularity": 1000,
                "episodes": 12,
                "duration": 24,
                "season_year": 2020,
                "status": "FINISHED",
                "is_adult": anime_id == 7,
                "format": "TV",
                "genres": ["Drama", "Mystery", "Psychological", "Thriller"],
                "tags": [
                    {"name": "Survival", "rank": 90},
                    {"name": "Detective", "rank": 90},
                    {"name": "Crime", "rank": 90},
                    {"name": "Conspiracy", "rank": 90},
                    {"name": "Ensemble Cast", "rank": 95},
                ],
            }
        )
    index = VectorIndex.build(items)
    monkeypatch.setattr(recs, "get_index", lambda: index)
    return index


@pytest.mark.asyncio
async def test_recs_start_validates_input_and_seed_constraints(
    client: AsyncClient, start_index
):
    cases = [
        ({}, 422, "Provide"),
        ({"liked_ids": [1, 3, 4, 5, 6, 8]}, 422, "at most 5"),
        ({"liked_ids": [1, 3]}, 422, "At least 3"),
        ({"liked_ids": [1, 2, 3]}, 422, "share a franchise"),
        ({"liked_ids": [1, 1, 3]}, 422, "duplicates"),
        ({"liked_ids": [1, 3, 999]}, 404, "not found"),
        ({"liked_ids": [1, 3, 7]}, 404, "restricted"),
    ]
    for payload, status_code, message in cases:
        response = await client.post("/api/recs/start", json=payload)
        assert response.status_code == status_code
        detail = _detail_message(response.json()["detail"])
        assert message.lower() in detail.lower()


@pytest.mark.asyncio
async def test_recs_start_accepts_five_distinct_ids_and_empty_ids_with_quiz(
    client: AsyncClient, start_index
):
    quiz_answers = {"mood": "tense", "themes": "mystery"}
    five = await client.post(
        "/api/recs/start",
        json={"liked_ids": [1, 3, 4, 5, 6], "quiz_answers": quiz_answers, "limit": 1},
    )
    assert five.status_code == 200, five.text

    empty = await client.post(
        "/api/recs/start",
        json={"liked_ids": [], "quiz_answers": quiz_answers, "limit": 1},
    )
    assert empty.status_code == 200, empty.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "expected_excluded_ids"),
    [
        pytest.param(
            {"quiz_answers": {"mood": "tense", "themes": "mystery"}, "limit": 1},
            None,
            id="quiz-only",
        ),
        # Liked IDs 1, 3, 4 belong to franchises 10, 30, 40. The fixture's
        # titles in those franchises are IDs 1, 2, 3, 4.
        pytest.param(
            {"liked_ids": [1, 3, 4], "limit": 10},
            {1, 2, 3, 4},
            id="liked-titles-only",
        ),
        pytest.param(
            {
                "quiz_answers": {"mood": "tense", "themes": "mystery"},
                "liked_ids": [1, 3, 4],
                "limit": 10,
            },
            {1, 2, 3, 4},
            id="quiz-and-liked-titles",
        ),
    ],
)
async def test_recs_start_accepts_quiz_titles_and_both_and_excludes_franchises(
    client: AsyncClient,
    start_index,
    payload: dict,
    expected_excluded_ids: set[int] | None,
):
    if "quiz_answers" in payload:
        from app.recs.quiz import parse_quiz_answers

        genres, tags, _, _ = parse_quiz_answers(payload["quiz_answers"])
        missing = start_index.validate_vocabulary(list(genres) + list(tags))
        assert not missing, f"payload={payload!r}; missing quiz vocabulary={missing}"

    response = await client.post("/api/recs/start", json=payload)
    assert response.status_code == 200, f"payload={payload!r}"
    rows = response.json()
    assert len(rows) <= payload["limit"], f"payload={payload!r}; rows={rows!r}"
    if expected_excluded_ids is not None:
        result_ids = {row["id"] for row in rows}
        assert result_ids.isdisjoint(expected_excluded_ids), (
            f"payload={payload!r}; expected exclusions={expected_excluded_ids}; "
            f"rows={rows!r}"
        )
    assert all(
        "coverImage" in row and "reason" in row for row in rows
    ), f"payload={payload!r}; rows={rows!r}"
    if "quiz_answers" in payload and "liked_ids" not in payload:
        assert rows, f"payload={payload!r}; rows={rows!r}"
        result_ids = [row["id"] for row in rows]
        assert len(result_ids) == len(
            set(result_ids)
        ), f"payload={payload!r}; duplicate result ids; rows={rows!r}"
        assert all(
            row["reason"].startswith("Matches ") for row in rows
        ), f"payload={payload!r}; rows={rows!r}"


@pytest.mark.asyncio
async def test_recs_start_returns_requested_limit_when_enough_candidates(
    client: AsyncClient, start_index
):
    payload = {"liked_ids": [1, 3, 4], "limit": 4}
    response = await client.post("/api/recs/start", json=payload)
    assert response.status_code == 200, f"payload={payload!r}"
    assert len(response.json()) == 4, f"payload={payload!r}"


@pytest.mark.asyncio
async def test_recs_start_returns_fewer_than_limit_and_is_deterministic(
    client: AsyncClient, start_index
):
    payload = {"liked_ids": [1, 3, 4], "limit": 10}
    first = await client.post("/api/recs/start", json=payload)
    second = await client.post("/api/recs/start", json=payload)
    assert first.status_code == 200, f"payload={payload!r}"
    assert len(first.json()) < payload["limit"], f"payload={payload!r}"
    assert first.json() == second.json(), f"payload={payload!r}"


@pytest.mark.asyncio
async def test_start_reason_features_belong_to_each_named_seed(
    client: AsyncClient, start_index
):
    payload = {"liked_ids": [1, 3, 4], "limit": 10}
    response = await client.post("/api/recs/start", json=payload)
    assert response.status_code == 200, f"payload={payload!r}"
    for row in response.json():
        result_record = start_index.get(row["id"])
        reason = row["reason"].removeprefix("Because you liked ").rstrip(".")
        matches = re.findall(r"(?:^| and )([^()]+) \(([^()]*)\)", reason)
        assert matches, f"payload={payload!r}; reason={row['reason']!r}"
        assert (
            "Ensemble Cast" not in row["reason"]
        ), f"payload={payload!r}; reason={row['reason']!r}"
        for seed_name, feature_text in matches:
            seed = next(
                (
                    record
                    for record in start_index.records
                    if record.title == seed_name.strip()
                ),
                None,
            )
            assert seed is not None, (
                f"payload={payload!r}; unknown liked title {seed_name!r}; "
                f"full reason={row['reason']!r}"
            )
            for feature in feature_text.split(", "):
                assert (
                    feature in seed.genres or feature in seed.tags
                ), f"payload={payload!r}; seed={seed_name!r}; feature={feature!r}"
                assert (
                    feature in result_record.genres or feature in result_record.tags
                ), f"payload={payload!r}; result={row['id']}; feature={feature!r}"


@pytest.mark.asyncio
async def test_quiz_unknown_vocabulary_warning_is_logged_once(
    client: AsyncClient, start_index, caplog
):
    caplog.set_level(logging.WARNING, logger="app.recs.quiz")
    response = await client.post("/api/recs/quiz", json={"answers": {"mood": "cozy"}})
    assert response.status_code == 200
    warnings = [
        record
        for record in caplog.records
        if "unknown vocabulary terms" in record.getMessage()
    ]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_get_quiz_endpoint(client: AsyncClient):
    """GET /api/quiz returns the 7 questions."""
    response = await client.get("/api/quiz")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 7
    q_ids = [q["id"] for q in data]
    assert "mood" in q_ids
    assert "length" in q_ids
    assert "era" in q_ids


@pytest.mark.asyncio
async def test_recs_similar_empty_or_404(client: AsyncClient):
    """GET /api/recs/similar/9999999 returns 404 for missing anime."""
    response = await client.get("/api/recs/similar/9999999")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_recs_me_unauthorized(client: AsyncClient):
    """GET /api/recs/me without auth returns 401."""
    response = await client.get("/api/recs/me")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_quiz_signed_in_requires_csrf_token(
    client: AsyncClient, start_index, register_user
):
    csrf = await register_user("quiz-csrf@example.com")
    body = {"answers": {"mood": "cozy"}}

    missing = await client.post("/api/recs/quiz", json=body)
    assert missing.status_code == 403

    allowed = await client.post(
        "/api/recs/quiz", json=body, headers={"X-CSRF-Token": csrf}
    )
    assert allowed.status_code == 200
    assert allowed.json()["quizVecStored"] is True


@pytest.mark.asyncio
async def test_recs_start_blends_two_titles(client: AsyncClient, monkeypatch):
    from app.api import recs

    quiet = ["Iyashikei", "Travel", "Rural"]
    crime = ["Detective", "Crime", "Conspiracy"]
    catalog = [
        (1, "Quiet Seed", ["Slice of Life"], quiet, False),
        (2, "Crime Seed", ["Mystery"], crime, False),
        (3, "Quiet Only", ["Slice of Life"], quiet, False),
        (4, "Crime Only", ["Mystery"], crime, False),
        (5, "Fits Both", ["Mystery"], quiet[:2] + crime[:2], False),
        (6, "Mature Both", ["Mystery"], quiet + crime, True),
        (7, "Unrelated Seed", ["Sports"], ["Football"], False),
    ]
    index = VectorIndex.build(
        [
            {
                "id": anime_id,
                "title_english": title,
                "franchise_id": anime_id,
                "average_score": 80,
                "popularity": 1000,
                "episodes": 12,
                "season_year": 2020,
                "status": "FINISHED",
                "format": "TV",
                "is_adult": adult,
                "genres": genres,
                "tags": [{"name": tag, "rank": 90} for tag in tags],
            }
            for anime_id, title, genres, tags, adult in catalog
        ]
    )
    monkeypatch.setattr(recs, "get_index", lambda: index)

    async def blend(ids: list[int], **extra: bool) -> tuple[int, list[dict] | dict]:
        response = await client.post(
            "/api/recs/start", json={"liked_ids": ids, "match_all": True, **extra}
        )
        return response.status_code, response.json()

    status_code, rows = await blend([1, 2])
    assert status_code == 200
    assert [row["id"] for row in rows] == [5]
    assert "Quiet Seed" in rows[0]["reason"] and "Crime Seed" in rows[0]["reason"]
    # The first chips shown name something from each title.
    shared = rows[0]["explanation"]["sharedTags"]
    assert set(shared[:2]) & set(quiet) and set(shared[:2]) & set(crime)

    assert await blend([1, 7]) == (200, [])
    _, rows = await blend([1, 2], include_mature=True)
    assert {row["id"] for row in rows} == {5, 6}
    for ids, expected in [([1, 1], 422), ([1], 422), ([1, 999], 404), ([1, 6], 404)]:
        assert (await blend(ids))[0] == expected, ids
