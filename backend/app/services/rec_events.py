"""Record recommendation impressions and user actions for model training.

Logging is best effort: a failed write is rolled back and logged, never raised,
so it can't break the request that triggered it. Call it after the request's
own work has been committed.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.rec_event import RecEvent

logger = logging.getLogger(__name__)


def impression_rows(
    user_id: int,
    surface: str,
    anime_ids: Iterable[int],
    engine_version: str | None = None,
    seed_id: int | None = None,
) -> list[dict[str, Any]]:
    """One row per shown title, sharing a request id so a batch can be rebuilt.

    seed_id is the title a "similar" batch was shown for.
    """
    request_id = uuid4().hex
    return [
        {
            "user_id": user_id,
            "event_type": "impression",
            "anime_id": anime_id,
            "surface": surface,
            "request_id": request_id,
            "position": position,
            "engine_version": engine_version or settings.REC_ENGINE_VERSION,
            "value": None if seed_id is None else str(seed_id),
        }
        for position, anime_id in enumerate(anime_ids)
    ]


def action_row(
    user_id: int, event_type: str, anime_id: int, value: Any = None
) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "event_type": event_type,
        "anime_id": anime_id,
        "value": None if value is None else str(value),
    }


async def record_events(db: AsyncSession, rows: list[dict[str, Any]]) -> None:
    if not settings.REC_EVENTS_ENABLED or not rows:
        return
    try:
        db.add_all([RecEvent(**row) for row in rows])
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()
        logger.warning("Could not record %d rec events", len(rows), exc_info=True)


async def user_events(db: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    """A user's own events, for their data download."""
    rows = await db.execute(
        select(RecEvent)
        .where(RecEvent.user_id == user_id)
        .order_by(RecEvent.created_at, RecEvent.id)
    )
    return [
        {
            "event_type": e.event_type,
            "anime_id": e.anime_id,
            "surface": e.surface,
            "position": e.position,
            "value": e.value,
            "created_at": e.created_at.isoformat(),
        }
        for e in rows.scalars().all()
    ]


async def purge_old_events(db: AsyncSession, now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(UTC)) - timedelta(
        days=settings.REC_EVENTS_RETENTION_DAYS
    )
    result = await db.execute(delete(RecEvent).where(RecEvent.created_at < cutoff))
    await db.commit()
    return result.rowcount or 0


def pseudonymous_user_id(user_id: int) -> str:
    """Stable per-user key for training files, unlinkable without the server secret."""
    key = settings.REC_EXPORT_SALT or settings.JWT_SECRET_KEY
    return hmac.new(
        key.encode(),
        f"rec-events:{user_id}".encode(),
        hashlib.sha256,
    ).hexdigest()[:16]
