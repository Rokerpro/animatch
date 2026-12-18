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
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

MLAnswer = tuple[list[float | None], float]  # scores in candidate order, blend weight

_client: httpx.Client | None = None
_down_until = 0.0


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=settings.REC_ML_TIMEOUT_SECONDS)
    return _client


def _parse(body: Any, n: int) -> tuple[list[float | None], float, str]:
    scores, blend, version = body["scores"], float(body["blend"]), str(body["version"])
    if not isinstance(scores, list) or len(scores) != n:
        raise ValueError("score count does not match candidates")
    if not 0.0 <= blend <= 1.0:
        raise ValueError("blend out of range")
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
    return clean, blend, "".join(ch for ch in version if ch.isalnum())[:12]


class MLScorer:
    """One per request; remembers which model version answered, for event logging."""

    def __init__(self) -> None:
        self.version: str | None = None

    def __call__(self, positive: list[int], candidates: list[int]) -> MLAnswer | None:
        global _down_until
        if not candidates or time.monotonic() < _down_until:
            return None
        headers = (
            {"Authorization": f"Bearer {settings.REC_ML_TOKEN}"}
            if settings.REC_ML_TOKEN
            else {}
        )
        try:
            resp = _http().post(
                settings.REC_ML_URL.rstrip("/") + "/score",
                json={"positive": positive, "candidates": candidates},
                headers=headers,
            )
            resp.raise_for_status()
            scores, blend, version = _parse(resp.json(), len(candidates))
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
            _down_until = time.monotonic() + settings.REC_ML_COOLDOWN_SECONDS
            logger.warning(
                "ML scoring unavailable, using heuristic ranking: %s",
                type(err).__name__,
            )
            return None
        self.version = version
        return scores, blend

    def engine_version(self) -> str:
        """What produced the ranking, as stored on impressions (column holds 32 chars)."""
        base = settings.REC_ENGINE_VERSION
        return f"{base}+ml-{self.version}"[:32] if self.version else base


def get_ml_scorer() -> MLScorer | None:
    return MLScorer() if settings.REC_ML_URL else None


def reset_ml_state() -> None:
    """For tests: forget a cooldown."""
    global _down_until
    _down_until = 0.0
