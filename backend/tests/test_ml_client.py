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
