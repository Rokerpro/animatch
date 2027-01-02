"""Tests for the optional external scoring client (REC_ML_URL)."""

import json
from collections.abc import Callable

import httpx
import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.recs import _similar_cache
from app.core.config import settings
from app.models.rec_event import RecEvent
from app.recs import ml_client
from app.recs.engine import blend_ml_scores, rebuild_index_from_db
from app.recs.ml_client import MLScorer


@pytest.fixture
async def indexed(seeded_catalog, db_session: AsyncSession) -> None:
    await rebuild_index_from_db(db_session)


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch):
    """Point the client at a fake service; returns a setter for its handler and a call log."""
    calls: list[httpx.Request] = []
    handler: list[Callable[[httpx.Request], httpx.Response]] = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler[0](request)

    monkeypatch.setattr(settings, "REC_ML_URL", "http://ml.test/")
    monkeypatch.setattr(settings, "REC_ML_TOKEN", "secret")
    monkeypatch.setattr(
        ml_client, "_client", httpx.Client(transport=httpx.MockTransport(dispatch))
    )
    ml_client.reset_ml_state()

    def set_handler(h: Callable[[httpx.Request], httpx.Response]) -> None:
        handler[:] = [h]

    yield set_handler, calls
    ml_client.reset_ml_state()


def answer(scores, blend=0.25, version="a96361e6fe01"):
    return lambda request: httpx.Response(
        200, json={"model": "m", "version": version, "blend": blend, "scores": scores}
    )


def test_blend_keeps_unscored_titles():
    cos = np.array([0.5, 0.2, 0.9])
    out = blend_ml_scores(cos, ([1.0, None, 0.0], 0.25))
    assert np.allclose(out, [0.625, 0.2, 0.675])
    assert blend_ml_scores(cos, None) is cos


def test_scorer_sends_request_and_reads_answer(service):
    set_handler, calls = service
    set_handler(answer([0.9, None], version="ab/12!cd"))
    scorer = MLScorer()
    assert scorer([1], [2, 3]) == ([0.9, None], 0.25)
    req = calls[0]
    assert str(req.url) == "http://ml.test/score"
    assert req.headers["Authorization"] == "Bearer secret"
    assert scorer.engine_version() == f"{settings.REC_ENGINE_VERSION}+ml-ab12cd"


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500, json={}),
        lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")),
        answer([0.9]),  # wrong length
        answer([0.9, 0.1], blend=2.0),
        answer([0.9, "high"]),
        answer([0.9, True]),
        lambda r: httpx.Response(200, text="not json"),
    ],
)
def test_bad_answers_fall_back_and_cool_down(service, handler):
    set_handler, calls = service
    set_handler(handler)
    scorer = MLScorer()
    assert scorer([1], [2, 3]) is None
    assert scorer([1], [2, 3]) is None
    assert len(calls) == 1  # second call skipped during the cooldown
    assert scorer.engine_version() == settings.REC_ENGINE_VERSION


def test_disabled_without_url(monkeypatch):
    monkeypatch.setattr(settings, "REC_ML_URL", "")
    assert ml_client.get_ml_scorer() is None


@pytest.mark.asyncio
async def test_similar_uses_scores_and_logs_model_version(
    client, indexed, register_user, db_session, service
):
    set_handler, _ = service
    set_handler(lambda r: httpx.Response(503))
    await register_user("ml-similar@example.com")
    plain = [r["id"] for r in (await client.get("/api/recs/similar/16498?n=5")).json()]
    assert len(plain) >= 2

    # Service ranks the plain list's last title first; with full weight it should lead.
    favourite = plain[-1]

    def boost(request: httpx.Request) -> httpx.Response:
        candidates = json.loads(request.content)["candidates"]
        return answer([1.0 if c == favourite else -1.0 for c in candidates], blend=1.0)(
            request
        )

    _similar_cache.clear()
    ml_client.reset_ml_state()
    set_handler(boost)
    ranked = [r["id"] for r in (await client.get("/api/recs/similar/16498?n=5")).json()]
    assert ranked[0] == favourite

    db_session.expire_all()
    rows = (
        (await db_session.execute(select(RecEvent).order_by(RecEvent.id)))
        .scalars()
        .all()
    )
    versions = [e.engine_version for e in rows if e.surface == "similar"]
    assert versions[: len(plain)] == [settings.REC_ENGINE_VERSION] * len(plain)
    assert set(versions[len(plain) :]) == {
        f"{settings.REC_ENGINE_VERSION}+ml-a96361e6fe01"
    }


@pytest.mark.asyncio
async def test_similar_falls_back_when_service_fails(
    client, indexed, monkeypatch, service
):
    set_handler, _ = service
    monkeypatch.setattr(settings, "REC_ML_URL", "")
    plain = (await client.get("/api/recs/similar/16498?n=5")).json()

    _similar_cache.clear()
    monkeypatch.setattr(settings, "REC_ML_URL", "http://ml.test/")
    set_handler(lambda r: httpx.Response(500))
    assert (await client.get("/api/recs/similar/16498?n=5")).json() == plain


def test_apply_ml_rank_puts_ranked_pool_on_top():
    from types import SimpleNamespace

    from app.recs.engine import apply_ml_rank

    index = SimpleNamespace(records=[SimpleNamespace(id=i * 10) for i in range(4)])
    final = np.array([0.9, 0.8, 0.7, 0.1])
    seen = {}

    def ranker(items, ids):
        seen["ids"] = ids
        return [None, -0.2, 0.9, 0.0][: len(ids)]

    out = apply_ml_rank(final, [0, 1, 2, 3], [], index, ranker)
    assert seen["ids"] == [0, 10, 20, 30]  # sent in heuristic order
    assert np.argsort(-out).tolist()[:3] == [2, 3, 1] and out[0] == 0.9
    assert apply_ml_rank(final, [0, 1, 2, 3], [], index, lambda i, c: None) is final


def test_rank_sends_list_and_survives_a_missing_endpoint(service):
    set_handler, calls = service
    set_handler(answer([0.4, None]))
    scorer = MLScorer()
    items = [{"anime_id": 5, "status": "completed", "rating": 9}]
    assert scorer.rank(items, [1, 2]) == [0.4, None]
    assert json.loads(calls[0].content) == {
        "items": [{"id": 5, "status": "completed", "rating": 9}],
        "candidates": [1, 2],
    }
    assert str(calls[0].url) == "http://ml.test/rank"

    # A service without a ranker: /rank fails and cools down, /score keeps working.
    set_handler(
        lambda r: (
            httpx.Response(404, json={}) if r.url.path == "/rank" else answer([0.5])(r)
        )
    )
    assert scorer.rank(items, [1]) is None
    assert scorer([1], [2]) == ([0.5], 0.25)
    assert [c.url.path for c in calls[1:]] == ["/rank", "/score"]
    assert scorer.rank(items, [1]) is None and len(calls) == 3  # cooled down


@pytest.mark.asyncio
async def test_for_you_uses_ranker_and_logs_version(
    client, indexed, register_user, db_session, service
):
    set_handler, _ = service
    headers = {"X-CSRF-Token": await register_user("ml-foryou@example.com")}
    for anime_id, rating in {154587: 10, 16498: 9, 5114: 8}.items():
        await client.put(
            f"/api/list/{anime_id}",
            json={"status": "completed", "rating": rating},
            headers=headers,
        )
    set_handler(lambda r: httpx.Response(503))
    body = (await client.get("/api/recs/me?n=5")).json()
    plain = [r["id"] for r in body]
    assert len(plain) >= 2 and all(r["similarity"] is not None for r in body)

    favourite = plain[-1]

    def boost(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert {it["id"] for it in body["items"]} >= {154587, 16498, 5114}
        scores = [1.0 if c == favourite else 0.0 for c in body["candidates"]]
        return answer(scores, version="ranker123")(request)

    ml_client.reset_ml_state()
    set_handler(boost)
    ranked = (await client.get("/api/recs/me?n=5")).json()
    assert ranked[0]["id"] == favourite
    assert all(r["similarity"] is None for r in ranked)  # not what ordered them

    db_session.expire_all()
    rows = (
        (await db_session.execute(select(RecEvent).order_by(RecEvent.id)))
        .scalars()
        .all()
    )
    versions = [e.engine_version for e in rows if e.surface == "for_you"]
    assert versions[: len(plain)] == [settings.REC_ENGINE_VERSION] * len(plain)
    assert set(versions[len(plain) :]) == {
        f"{settings.REC_ENGINE_VERSION}+ml-ranker123"
    }


@pytest.mark.asyncio
async def test_new_recs_use_discovery_ranker_only_with_a_profile(
    client, indexed, register_user, db_session, service
):
    set_handler, calls = service
    quiz = {"quiz_answers": {"mood": "epic", "length": "any", "era": "any"}}
    set_handler(lambda r: httpx.Response(500))

    # No list or likes: quiz fallback, the ranker is never asked.
    headers = {"X-CSRF-Token": await register_user("ml-new-empty@example.com")}
    first = await client.post("/api/recs/new?n=5", json=quiz, headers=headers)
    assert first.json()["mode"] == "quiz_fallback" and not calls

    headers = {"X-CSRF-Token": await register_user("ml-new@example.com")}
    for anime_id, rating in {154587: 10, 16498: 9, 5114: 4}.items():
        await client.put(
            f"/api/list/{anime_id}",
            json={"status": "completed", "rating": rating},
            headers=headers,
        )
    set_handler(lambda r: httpx.Response(503))
    response = await client.post("/api/recs/new?n=5", json=quiz, headers=headers)
    assert response.json()["mode"] == "novelty"
    plain = [r["id"] for r in response.json()["results"]]
    assert len(plain) >= 2 and calls[-1].url.path == "/rank/new"

    favourite = plain[-1]

    def boost(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rank/new"
        body = json.loads(request.content)
        assert {it["id"] for it in body["items"]} >= {154587}
        scores = [1.0 if c == favourite else 0.0 for c in body["candidates"]]
        return answer(scores, version="newrank1")(request)

    ml_client.reset_ml_state()
    set_handler(boost)
    response = await client.post("/api/recs/new?n=5", json=quiz, headers=headers)
    ranked = response.json()["results"]
    assert ranked[0]["id"] == favourite
    assert all(r["similarity"] is None for r in ranked)

    db_session.expire_all()
    versions = [
        e.engine_version
        for e in (await db_session.execute(select(RecEvent).order_by(RecEvent.id)))
        .scalars()
        .all()
        if e.surface == "new"
    ]
    assert versions[-1] == f"{settings.REC_ENGINE_VERSION}+ml-newrank1"
    assert settings.REC_ENGINE_VERSION in versions
