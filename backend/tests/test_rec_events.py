"""Tests for the recommendation interaction log."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.natural_language_usage import NaturalLanguageUsage
from app.models.rec_event import RecEvent
from app.models.user import User
from app.recs.engine import rebuild_index_from_db
from app.services.rec_events import (
    pseudonymous_user_id,
    purge_old_events,
    record_events,
)


@pytest.fixture
async def indexed(seeded_catalog, db_session: AsyncSession) -> None:
    await rebuild_index_from_db(db_session)


async def events(db: AsyncSession) -> list[RecEvent]:
    db.expire_all()
    rows = await db.execute(select(RecEvent).order_by(RecEvent.id))
    return list(rows.scalars().all())


@pytest.mark.asyncio
async def test_list_actions_are_logged(client, indexed, register_user, db_session):
    headers = {"X-CSRF-Token": await register_user("ev-list@example.com")}

    await client.put("/api/list/16498", json={"status": "watching"}, headers=headers)
    await client.put("/api/list/16498", json={"progress": 3}, headers=headers)
    await client.put(
        "/api/list/16498", json={"status": "completed", "rating": 9}, headers=headers
    )
    # Unchanged values are not logged again.
    await client.put("/api/list/16498", json={"rating": 9}, headers=headers)
    await client.delete("/api/list/16498", headers=headers)

    logged = [(e.event_type, e.value) for e in await events(db_session)]
    assert logged == [
        ("add_to_list", "watching"),
        ("progress", "3"),
        ("status_change", "completed"),
        ("rate", "9"),
        ("remove_from_list", None),
    ]


@pytest.mark.asyncio
async def test_impressions_views_and_feedback_are_logged(
    client, indexed, register_user, db_session
):
    headers = {"X-CSRF-Token": await register_user("ev-recs@example.com")}
    for anime_id, rating in {154587: 10, 16498: 9, 5114: 8}.items():
        await client.put(
            f"/api/list/{anime_id}",
            json={"status": "completed", "rating": rating},
            headers=headers,
        )

    shown = [r["id"] for r in (await client.get("/api/recs/me?n=5")).json()]
    assert shown
    await client.get(f"/api/anime/{shown[0]}")
    await client.put(f"/api/recs/feedback/{shown[1]}", headers=headers)
    await client.put(f"/api/recs/feedback/{shown[1]}", headers=headers)  # idempotent
    await client.delete(f"/api/recs/feedback/{shown[1]}", headers=headers)

    rows = [e for e in await events(db_session) if e.event_type != "add_to_list"]
    rows = [e for e in rows if e.event_type != "rate"]
    impressions = [e for e in rows if e.event_type == "impression"]
    assert [e.anime_id for e in impressions] == shown
    assert [e.position for e in impressions] == list(range(len(shown)))
    assert {e.surface for e in impressions} == {"for_you"}
    assert len({e.request_id for e in impressions}) == 1
    assert {e.engine_version for e in impressions} == {settings.REC_ENGINE_VERSION}
    assert [(e.event_type, e.anime_id) for e in rows[len(impressions) :]] == [
        ("view", shown[0]),
        ("not_interested", shown[1]),
        ("undo_not_interested", shown[1]),
    ]


@pytest.mark.asyncio
async def test_signed_out_requests_log_nothing(client, indexed, db_session):
    assert (await client.get("/api/recs/similar/16498")).status_code == 200
    assert (await client.get("/api/anime/16498")).status_code == 200
    assert await events(db_session) == []


@pytest.mark.asyncio
async def test_similar_logs_cached_results_for_signed_in_user(
    client, indexed, register_user, db_session
):
    await client.get("/api/recs/similar/16498")  # fills the anonymous cache
    await register_user("ev-similar@example.com")
    shown = [r["id"] for r in (await client.get("/api/recs/similar/16498")).json()]
    logged = [e for e in await events(db_session) if e.surface == "similar"]
    assert [e.anime_id for e in logged] == shown
    assert {e.value for e in logged} == {"16498"}  # the title they were shown for


@pytest.mark.asyncio
async def test_disabled_logging_writes_nothing(
    client, indexed, register_user, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "REC_EVENTS_ENABLED", False)
    headers = {"X-CSRF-Token": await register_user("ev-off@example.com")}
    await client.put("/api/list/16498", json={"status": "watching"}, headers=headers)
    assert await events(db_session) == []


@pytest.mark.asyncio
async def test_failed_write_does_not_break_request(
    client, indexed, register_user, db_session
):
    headers = {"X-CSRF-Token": await register_user("ev-fail@example.com")}
    # anime_id has no FK, but user_id does: an unknown user makes the insert fail.
    await record_events(
        db_session,
        [{"user_id": 999999, "event_type": "view", "anime_id": 16498}],
    )
    saved = await client.put(
        "/api/list/16498", json={"status": "watching"}, headers=headers
    )
    assert saved.status_code == 200


@pytest.mark.asyncio
async def test_undo_hide_survives_a_failed_event_write(
    client, indexed, register_user, monkeypatch
):
    headers = {"X-CSRF-Token": await register_user("ev-undo@example.com")}
    await client.put("/api/recs/feedback/16498", headers=headers)
    monkeypatch.setattr(
        "app.api.recs.action_row",
        lambda *_: {"user_id": 999999, "event_type": "view", "anime_id": 16498},
    )
    undone = await client.delete("/api/recs/feedback/16498", headers=headers)
    assert undone.status_code == 200
    assert undone.json()["anime_ids"] == []


@pytest.mark.asyncio
async def test_export_and_account_deletion(client, indexed, register_user, db_session):
    headers = {"X-CSRF-Token": await register_user("ev-gdpr@example.com")}
    await client.put("/api/list/16498", json={"status": "watching"}, headers=headers)
    user_id = await db_session.scalar(
        select(User.id).where(User.email == "ev-gdpr@example.com")
    )
    today = datetime.now(UTC).date()
    db_session.add(
        NaturalLanguageUsage(user_id=user_id, usage_date=today, request_count=2)
    )
    await db_session.commit()

    exported = (await client.get("/api/auth/me/export")).json()
    assert exported["ask_requests"] == [{"date": today.isoformat(), "count": 2}]
    assert [e["event_type"] for e in exported["recommendation_events"]] == [
        "add_to_list"
    ]

    deleted = await client.delete("/api/auth/me", headers=headers)
    assert deleted.status_code == 200
    assert await events(db_session) == []
    assert (await db_session.execute(select(NaturalLanguageUsage.id))).all() == []


@pytest.mark.asyncio
async def test_purge_keeps_recent_events(db_session):
    user = User(email="ev-purge@example.com", password_hash="x", display_name="x")
    db_session.add(user)
    await db_session.commit()
    now = datetime.now(UTC)
    old = now - timedelta(days=settings.REC_EVENTS_RETENTION_DAYS + 1)
    db_session.add_all(
        [
            RecEvent(user_id=user.id, event_type="view", anime_id=1, created_at=old),
            RecEvent(user_id=user.id, event_type="view", anime_id=2, created_at=now),
        ]
    )
    await db_session.commit()

    assert await purge_old_events(db_session, now=now) == 1
    assert [e.anime_id for e in await events(db_session)] == [2]


def test_pseudonymous_ids_are_stable_and_distinct():
    assert pseudonymous_user_id(1) == pseudonymous_user_id(1)
    assert pseudonymous_user_id(1) != pseudonymous_user_id(2)
    assert pseudonymous_user_id(1) != "1"
