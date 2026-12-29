import pytest
from conftest import Authenticate, FakeWeb
from litestar import Litestar
from litestar.testing import AsyncTestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from test_parsing import FEED

from gazzly.db import SessionFactory
from gazzly.ingest import subscriptions
from gazzly.ingest.catalog import sync_catalog
from gazzly.models import Source

Client = AsyncTestClient[Litestar]


async def test_sources_need_login(client: Client) -> None:
    assert (await client.get("/api/sources")).status_code == 401
    assert (await client.post("/api/sources", json={"address": "news.test"})).status_code == 401


async def test_preview_shows_headlines_without_saving(
    client: Client, web: FakeWeb, authenticate: Authenticate, db: AsyncSession
) -> None:
    web.add("https://news.test/rss", FEED)
    response = await client.post(
        "/api/sources/preview", json={"address": "news.test"}, headers=await authenticate("anna")
    )
    assert response.status_code == 200
    assert response.json()["items"][0] == {"title": "First story", "url": "https://news.test/a"}
    assert await db.scalar(select(func.count()).select_from(Source)) == 0


async def test_each_user_has_own_sources(client: Client, web: FakeWeb, authenticate: Authenticate) -> None:
    web.add("https://news.test/rss", FEED)
    anna, boris = await authenticate("anna"), await authenticate("boris")
    added = await client.post("/api/sources", json={"address": "news.test"}, headers=anna)
    assert added.status_code == 201
    assert added.json()["url"] == "https://news.test/rss"
    again = await client.post("/api/sources", json={"address": "https://news.test/rss"}, headers=anna)
    assert again.json()["id"] == added.json()["id"]
    assert len((await client.get("/api/sources", headers=anna)).json()) == 1
    assert (await client.get("/api/sources", headers=boris)).json() == []
    address = f"/api/sources/{added.json()['id']}"
    assert (await client.delete(address, headers=boris)).status_code == 404
    assert (await client.delete(address, headers=anna)).status_code == 204
    assert (await client.get("/api/sources", headers=anna)).json() == []


async def test_catalog_site_is_reused(
    client: Client, web: FakeWeb, authenticate: Authenticate, session_factory: SessionFactory
) -> None:
    async with session_factory.begin() as own:
        await sync_catalog(own)
    response = await client.post(
        "/api/sources", json={"address": "habr.com"}, headers=await authenticate("anna")
    )
    assert response.json()["title"] == "Хабр"


async def test_different_spellings_are_one_source(
    client: Client, web: FakeWeb, authenticate: Authenticate
) -> None:
    anna = await authenticate("anna")
    links = "".join(f'<a href="/story-number-{n}-here">A long enough headline {n}</a>' for n in range(4))
    for address in ("https://lab.test", "https://lab.test/", "https://www.lab.test/?utm_source=x"):
        web.add(address, links)
        assert (await client.post("/api/sources", json={"address": address}, headers=anna)).status_code == 201
    assert len((await client.get("/api/sources", headers=anna)).json()) == 1


async def test_impossible_source_id_is_not_found(client: Client, authenticate: Authenticate) -> None:
    response = await client.delete("/api/sources/99999999999", headers=await authenticate("anna"))
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("address", "body", "status", "reason"),
    [
        ("silent.test", None, 422, "unreachable"),
        ("empty.test", "<p>Hello</p>", 422, "no_news"),
        ("http://user@", None, 422, "no_news"),
        ("[foo", None, 422, "no_news"),
        ("localhost:55432", None, 422, "no_news"),
        ("exa\x00mple.com", None, 422, "no_news"),
    ],
)
async def test_problems_are_explained(
    client: Client,
    web: FakeWeb,
    authenticate: Authenticate,
    address: str,
    body: str | None,
    status: int,
    reason: str,
) -> None:
    if body is not None:
        web.add(f"https://{address}", body)
    response = await client.post(
        "/api/sources", json={"address": address}, headers=await authenticate("anna")
    )
    assert (response.status_code, response.json()) == (status, {"reason": reason})


async def test_number_of_sources_is_limited(
    client: Client, web: FakeWeb, authenticate: Authenticate, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subscriptions, "MAX_SOURCES", 1)
    anna = await authenticate("anna")
    for site in ("one.test", "two.test"):
        web.add(f"https://{site}/rss", FEED)
    assert (await client.post("/api/sources", json={"address": "one.test"}, headers=anna)).status_code == 201
    response = await client.post("/api/sources", json={"address": "two.test"}, headers=anna)
    assert (response.status_code, response.json()) == (409, {"reason": "limit"})
