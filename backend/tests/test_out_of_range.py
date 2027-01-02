"""Values PostgreSQL cannot store are refused, not answered with a 500.

SQLite takes most of these, so the PostgreSQL run is the one that proves it.
"""

import os

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from app.main import refuse_unstorable_value

BIG = 2**31  # one more than an INTEGER column holds


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("GET", f"/api/anime/{BIG}", None),
        ("GET", f"/api/anime/{BIG}/seasons", None),
        ("GET", f"/api/recs/similar/{BIG}", None),
        ("GET", f"/api/list/statuses?ids=1,{BIG}", None),
        pytest.param(
            "GET",
            f"/api/anime?page={2**60}",
            None,
            marks=pytest.mark.skipif(
                not os.environ.get("TEST_DATABASE_URL"),
                reason="SQLite's driver fails on this before the database sees it",
            ),
        ),
        ("GET", "/api/anime?q=%00", None),
        ("GET", "/api/cards/%00", None),
        ("PUT", f"/api/list/{BIG}", {"status": "planning"}),
        ("PUT", "/api/list/21", {"progress": BIG}),
        ("DELETE", f"/api/list/{BIG}", None),
        ("PUT", f"/api/recs/feedback/{BIG}", {}),
        ("DELETE", f"/api/recs/feedback/{BIG}", None),
        ("POST", "/api/recs/new", {"liked_ids": [BIG]}),
    ],
)
async def test_unstorable_values_are_not_a_server_error(
    client: AsyncClient, seeded_catalog, register_user, method, path, body
):
    headers = {"X-CSRF-Token": await register_user("range@example.com")}
    response = await client.request(method, path, json=body, headers=headers)
    assert response.status_code < 500


async def test_other_database_errors_are_still_raised():
    error = IntegrityError("INSERT", {}, Exception("duplicate key"))
    with pytest.raises(IntegrityError):
        await refuse_unstorable_value(None, error)
