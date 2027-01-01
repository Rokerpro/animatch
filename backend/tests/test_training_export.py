"""Tests for the model training snapshot export."""

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.list_entry import ListEntry
from app.models.rec_event import RecEvent
from app.models.user import User
from app.services.rec_events import pseudonymous_user_id
from app.services.training_export import SCHEMA_VERSION, write_training_snapshot

MATURE_ID = 113425  # isAdult + Ecchi in the fixtures
SAFE_ID = 16498


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
async def user(seeded_catalog, db_session: AsyncSession) -> User:
    user = User(email="snap@example.com", password_hash="x", display_name="x")
    db_session.add(user)
    await db_session.commit()
    for anime_id in (SAFE_ID, MATURE_ID):
        db_session.add(
            ListEntry(user_id=user.id, anime_id=anime_id, status="completed", rating=9)
        )
        db_session.add(
            RecEvent(
                user_id=user.id,
                event_type="impression",
                anime_id=anime_id,
                surface="for_you",
                request_id="r1",
                position=0,
                engine_version="heuristic-v1",
            )
        )
    await db_session.commit()
    return user


@pytest.mark.asyncio
async def test_snapshot_files_and_manifest(user, db_session, tmp_path):
    manifest = await write_training_snapshot(db_session, tmp_path)

    catalog = read_jsonl(tmp_path / "catalog.jsonl")
    lists = read_jsonl(tmp_path / "lists.jsonl")
    events = read_jsonl(tmp_path / "events.jsonl")

    safe = next(row for row in catalog if row["id"] == SAFE_ID)
    assert "Action" in safe["genres"]
    assert all({"name", "rank", "is_spoiler"} <= set(t) for t in safe["tags"])

    assert [row["anime_id"] for row in lists] == [SAFE_ID]
    assert lists[0]["user"] == pseudonymous_user_id(user.id)
    assert lists[0]["rating"] == 9
    assert [(e["anime_id"], e["request_id"]) for e in events] == [(SAFE_ID, "r1")]

    on_disk = json.loads((tmp_path / "manifest.json").read_text())
    assert on_disk == manifest
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["files"]["catalog.jsonl"]["rows"] == len(catalog)
    assert manifest["catalog_hash"] == manifest["files"]["catalog.jsonl"]["sha256"]


@pytest.mark.asyncio
async def test_snapshot_never_contains_mature_titles(user, db_session, tmp_path):
    for n, seed_id in enumerate(
        (MATURE_ID, SAFE_ID)
    ):  # safe title, shown as similar to each seed
        db_session.add(
            RecEvent(
                user_id=user.id,
                event_type="impression",
                anime_id=SAFE_ID,
                surface="similar",
                request_id=f"similar-{n}",
                position=0,
                value=str(seed_id),
            )
        )
    await db_session.commit()
    await write_training_snapshot(db_session, tmp_path)
    for name in ("catalog.jsonl", "lists.jsonl", "events.jsonl"):
        text = (tmp_path / name).read_text()
        assert str(MATURE_ID) not in text
        assert "Ecchi" not in text
    seeds = [e["value"] for e in read_jsonl(tmp_path / "events.jsonl")]
    assert seeds == [None, None, str(SAFE_ID)]
    assert all(
        not row.get("is_adult") for row in read_jsonl(tmp_path / "catalog.jsonl")
    )


@pytest.mark.asyncio
async def test_snapshot_has_no_raw_user_data(user, db_session, tmp_path):
    await write_training_snapshot(db_session, tmp_path)
    for name in ("lists.jsonl", "events.jsonl"):
        text = (tmp_path / name).read_text()
        assert "snap@example.com" not in text
        assert '"user_id"' not in text


@pytest.mark.asyncio
async def test_catalog_hash_is_stable(user, db_session, tmp_path):
    first = await write_training_snapshot(db_session, tmp_path / "a")
    second = await write_training_snapshot(db_session, tmp_path / "b")
    assert first["catalog_hash"] == second["catalog_hash"]


def test_export_salt_overrides_jwt_secret(monkeypatch):
    before = pseudonymous_user_id(1)
    monkeypatch.setattr(settings, "REC_EXPORT_SALT", "a-dedicated-export-salt")
    salted = pseudonymous_user_id(1)
    assert salted != before
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "rotated-" + "x" * 32)
    assert pseudonymous_user_id(1) == salted
