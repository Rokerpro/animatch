"""Tests for importing a public MyAnimeList list by username."""

import json

import httpx
import pytest
import respx

from app.core.config import settings
from app.services.mal_api import MAL_API_BASE

LIST_URL = f"{MAL_API_BASE}/users/someone/animelist"


def _item(mal_id: int, title: str, status: str, score: int, watched: int) -> dict:
    return {
        "node": {"id": mal_id, "title": title},
        "list_status": {
            "status": status,
            "score": score,
            "num_episodes_watched": watched,
        },
    }


@pytest.fixture
def mal_configured(monkeypatch):
    monkeypatch.setattr(settings, "MAL_CLIENT_ID", "test-client-id")


@pytest.mark.asyncio
@respx.mock
async def test_username_import_follows_pages_and_matches_catalog(
    client, seeded_catalog, register_user, mal_configured
):
    csrf = await register_user("mal-user-import@example.com")
    headers = {"X-CSRF-Token": csrf}
    next_url = f"{LIST_URL}?offset=1000&limit=1000&fields=list_status"
    # The offset route is registered first so page two never falls through to
    # the first-page route.
    second = respx.get(LIST_URL, params={"offset": "1000"}).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    _item(
                        5114, "Fullmetal Alchemist: Brotherhood", "plan_to_watch", 0, 0
                    ),
                    _item(999999, "Not in catalog", "dropped", 4, 2),
                ],
                "paging": {},
            },
        )
    )
    first = respx.get(LIST_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [_item(16498, "Attack on Titan", "completed", 9, 3)],
                "paging": {"next": next_url},
            },
        )
    )

    preview = await client.post(
        "/api/list/import/username?dry_run=true",
        json={"username": "someone"},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json() == {
        "total_entries": 3,
        "to_import": 2,
        "skipped_existing": 0,
        "unmatched_count": 1,
        "unmatched": [{"title": "Not in catalog", "mal_id": 999999}],
    }
    assert (await client.get("/api/list")).json()["items"] == []
    sent = first.calls[0].request
    assert sent.headers["x-mal-client-id"] == "test-client-id"
    assert sent.url.params["nsfw"] == "true"
    assert second.called

    response = await client.post(
        "/api/list/import/username",
        json={"username": "someone"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    by_id = {
        row["animeId"]: row for row in (await client.get("/api/list")).json()["items"]
    }
    assert by_id[16498]["status"] == "completed"
    assert by_id[16498]["rating"] == 9
    assert by_id[16498]["source"] == "mal_import"
    assert by_id[5114]["status"] == "planning"
    assert by_id[5114]["rating"] is None

    again = await client.post(
        "/api/list/import/username",
        json={"username": "someone"},
        headers=headers,
    )
    assert again.json()["to_import"] == 0
    assert again.json()["skipped_existing"] == 2


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("upstream", "expected_status", "detail_fragment"),
    [
        (httpx.Response(404, json={"error": "not_found"}), 404, "No MyAnimeList user"),
        (httpx.Response(403, json={"error": "forbidden"}), 400, "private"),
        (httpx.Response(500), 502, "MyAnimeList"),
        (httpx.Response(200, json={"data": [], "paging": {}}), 400, "no anime"),
    ],
)
async def test_username_import_upstream_errors(
    client,
    seeded_catalog,
    register_user,
    mal_configured,
    upstream,
    expected_status,
    detail_fragment,
):
    csrf = await register_user(f"mal-user-error-{expected_status}@example.com")
    respx.get(LIST_URL).mock(return_value=upstream)
    response = await client.post(
        "/api/list/import/username",
        json={"username": "someone"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == expected_status
    assert detail_fragment in json.dumps(response.json())


@pytest.mark.asyncio
@respx.mock
async def test_username_import_network_failure_is_bad_gateway(
    client, seeded_catalog, register_user, mal_configured
):
    csrf = await register_user("mal-user-network@example.com")
    respx.get(LIST_URL).mock(side_effect=httpx.ConnectError("down"))
    response = await client.post(
        "/api/list/import/username",
        json={"username": "someone"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 502


@pytest.mark.asyncio
@respx.mock
async def test_username_import_ignores_offsite_pagination(
    client, seeded_catalog, register_user, mal_configured
):
    csrf = await register_user("mal-user-offsite@example.com")
    route = respx.get(LIST_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [_item(16498, "Attack on Titan", "watching", 0, 2)],
                "paging": {"next": "https://evil.example.com/steal"},
            },
        )
    )
    response = await client.post(
        "/api/list/import/username",
        json={"username": "someone"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_username_import_validation_config_and_auth(
    client, seeded_catalog, register_user, monkeypatch
):
    unauthenticated = await client.post(
        "/api/list/import/username", json={"username": "someone"}
    )
    assert unauthenticated.status_code in (401, 403)

    csrf = await register_user("mal-user-validation@example.com")
    headers = {"X-CSRF-Token": csrf}
    monkeypatch.setattr(settings, "MAL_CLIENT_ID", "")
    assert (await client.get("/api/features")).json()["mal_username_import"] is False
    unconfigured = await client.post(
        "/api/list/import/username", json={"username": "someone"}, headers=headers
    )
    assert unconfigured.status_code == 503

    monkeypatch.setattr(settings, "MAL_CLIENT_ID", "test-client-id")
    assert (await client.get("/api/features")).json()["mal_username_import"] is True
    for bad in ("x", "a" * 17, "../admin", "name with space", "a/b"):
        rejected = await client.post(
            "/api/list/import/username", json={"username": bad}, headers=headers
        )
        assert rejected.status_code == 422, bad
