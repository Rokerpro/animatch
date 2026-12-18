"""Optional client for an external scoring service, enabled by REC_ML_URL.

The service only scores candidates the engine already picked, so it can't add a
title the engine would hide. Any error, timeout or malformed answer returns None
and the engine keeps its own ranking. After a failure the client skips the
service for REC_ML_COOLDOWN_SECONDS, so an outage doesn't slow every request.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MLAnswer = tuple[list[float | None], float]  # scores in candidate order, blend weight
# For you: (user list items, candidate ids in heuristic order) -> scores, higher first.
MLRanker = Callable[[list[dict[str, Any]], list[int]], list[float | None] | None]

_client: httpx.Client | None = None
_down_until: dict[str, float] = {}  # per endpoint, so a missing /rank can't stop /score


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=settings.REC_ML_TIMEOUT_SECONDS)
    return _client


def _scores(body: Any, n: int) -> tuple[list[float | None], str]:
    scores, version = body["scores"], str(body["version"])
    if not isinstance(scores, list) or len(scores) != n:
        raise ValueError("score count does not match candidates")
    clean: list[float | None] = []
    for s in scores:
        if s is None:
            clean.append(None)
        elif (
            isinstance(s, int | float) and not isinstance(s, bool) and math.isfinite(s)
        ):
            clean.append(min(max(float(s), -1.0), 1.0))
        else:
            raise ValueError("score is not a number")
    return clean, "".join(ch for ch in version if ch.isalnum())[:12]


class MLScorer:
    """One per request; remembers which model version answered, for event logging."""

    def __init__(self) -> None:
        self.version: str | None = None

    def _post(self, path: str, payload: dict[str, Any], n: int) -> Any | None:
        """The JSON answer, or None (and a cooldown for this path) on any failure."""
        if not n or time.monotonic() < _down_until.get(path, 0.0):
            return None
        headers = (
            {"Authorization": f"Bearer {settings.REC_ML_TOKEN}"}
            if settings.REC_ML_TOKEN
            else {}
        )
        try:
            resp = _http().post(
                settings.REC_ML_URL.rstrip("/") + path, json=payload, headers=headers
            )
            resp.raise_for_status()
            body = resp.json()
            scores, version = _scores(body, n)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
            _down_until[path] = time.monotonic() + settings.REC_ML_COOLDOWN_SECONDS
            logger.warning(
                "ML %s unavailable, using heuristic ranking: %s",
                path,
                type(err).__name__,
            )
            return None
        return body, scores, version

    def __call__(self, positive: list[int], candidates: list[int]) -> MLAnswer | None:
        """Similar titles: cosine scores and the blend weight to mix them with."""
        got = self._post(
            "/score", {"positive": positive, "candidates": candidates}, len(candidates)
        )
        if got is None:
            return None
        body, scores, version = got
        try:
            blend = float(body["blend"])
        except (KeyError, TypeError, ValueError):
            blend = math.nan
        if not 0.0 <= blend <= 1.0:
            _down_until["/score"] = time.monotonic() + settings.REC_ML_COOLDOWN_SECONDS
            logger.warning("ML /score answered without a valid blend weight")
            return None
        self.version = version
        return scores, blend

    def rank(
        self, items: list[dict[str, Any]], candidates: list[int], path: str = "/rank"
    ) -> list[float | None] | None:
        """For you: a score per candidate (higher first), given the user's list."""
        payload = {
            "items": [
                {
                    "id": it["anime_id"],
                    "status": it["status"],
                    "rating": it.get("rating"),
                }
                for it in items
            ],
            "candidates": candidates,
        }
        got = self._post(path, payload, len(candidates))
        if got is None:
            return None
        _, scores, version = got
        self.version = version
        return scores

    def rank_new(
        self, items: list[dict[str, Any]], candidates: list[int]
    ) -> list[float | None] | None:
        """New to you: same contract as rank(), served by the discovery ranker."""
        return self.rank(items, candidates, "/rank/new")

    def engine_version(self) -> str:
        """What produced the ranking, as stored on impressions (column holds 32 chars)."""
        base = settings.REC_ENGINE_VERSION
        return f"{base}+ml-{self.version}"[:32] if self.version else base


def get_ml_scorer() -> MLScorer | None:
    return MLScorer() if settings.REC_ML_URL else None


def reset_ml_state() -> None:
    """For tests: forget cooldowns."""
    _down_until.clear()
