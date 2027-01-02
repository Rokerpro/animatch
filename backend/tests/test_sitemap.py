"""The sitemap lists public pages only, and shared cards stay out of search."""

from xml.etree import ElementTree

import pytest
from sqlalchemy import insert, select

from app.core.config import settings
from app.models.anime import Anime, Tag, anime_tags
from app.services.maturity import mature_anime_clause


@pytest.mark.asyncio
async def test_sitemap_lists_public_pages_without_mature_titles(
    client, seeded_catalog, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://animatch.test/")
    # Not flagged adult by AniList, mature only through a high-ranked adult tag.
    tag = Tag(name="Adult fixture", category="Theme", is_adult=True)
    db_session.add(tag)
    await db_session.flush()
    await db_session.execute(
        insert(anime_tags).values(anime_id=20, tag_id=tag.id, rank=90, is_spoiler=False)
    )
    await db_session.commit()
    mature = set(
        await db_session.scalars(select(Anime.id).where(mature_anime_clause()))
    )
    everything = set(await db_session.scalars(select(Anime.id)))
    assert 20 in mature and len(mature) > 1

    response = await client.get("/api/sitemap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert response.headers["cache-control"] == "public, max-age=3600"
    urls = [
        loc.text.removeprefix("https://animatch.test")
        for loc in ElementTree.fromstring(response.text).iter(
            "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
        )
    ]
    titles = {int(url.split("/")[2]) for url in urls if url.startswith("/anime/")}
    assert titles == everything - mature
    assert {url for url in urls if not url.startswith("/anime/")} == {
        "/",
        "/browse",
        "/quiz",
        "/card",
        "/match",
        "/privacy",
    }
